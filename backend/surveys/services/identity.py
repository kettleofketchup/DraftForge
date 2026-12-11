from django.db import transaction
from django.db.models import F

from surveys.models import EventSurvey, SurveyDraft, SurveyInvitation


def _fence_users(user_ids: list[int]) -> None:
    EventSurvey.objects.filter(
        pk__in=SurveyInvitation.objects.filter(user_id__in=user_ids).values("survey_id")
    ).update(state_version=F("state_version") + 1)
    SurveyInvitation.objects.filter(user_id__in=user_ids).update(
        invitation_fence=F("invitation_fence") + 1,
        reminder_fence=F("reminder_fence") + 1,
        invitation_lease_token=None,
        invitation_lease_until=None,
        reminder_lease_token=None,
        reminder_lease_until=None,
    )


def merge_invitation_identity(*, drop_user_id: int, keep_user_id: int) -> None:
    if (
        drop_user_id == keep_user_id
        or not SurveyInvitation.objects.filter(
            user_id__in=[drop_user_id, keep_user_id]
        ).exists()
    ):
        return
    with transaction.atomic():
        _fence_users([drop_user_id, keep_user_id])
        for dropped in SurveyInvitation.objects.filter(user_id=drop_user_id):
            kept = SurveyInvitation.objects.filter(
                user_id=keep_user_id, survey_id=dropped.survey_id
            ).first()
            if kept is None:
                dropped.user_id = keep_user_id
                dropped.save(update_fields=["user"])
                continue
            kept.submitted = kept.submitted or dropped.submitted
            kept.suppressed = kept.suppressed and dropped.suppressed
            for field in ("invitation_state", "reminder_state"):
                states = {getattr(kept, field), getattr(dropped, field)}
                if states != {"pending"}:
                    setattr(kept, field, "suppressed")
            kept.save(
                update_fields=[
                    "submitted",
                    "suppressed",
                    "invitation_state",
                    "reminder_state",
                ]
            )
            drafts = list(
                SurveyDraft.objects.filter(invitation_id__in=[kept.pk, dropped.pk])
            )
            SurveyDraft.objects.filter(invitation_id__in=[kept.pk, dropped.pk]).delete()
            if drafts and not kept.submitted:
                first = drafts[0]
                answers = dict(first.answers)
                safe = True
                for draft in drafts[1:]:
                    if draft.revision_id != first.revision_id or any(
                        key in answers and answers[key] != value
                        for key, value in draft.answers.items()
                    ):
                        safe = False
                        break
                    answers.update(draft.answers)
                if safe:
                    SurveyDraft.objects.create(
                        invitation=kept,
                        revision_id=first.revision_id,
                        answers=answers,
                        version=max(draft.version for draft in drafts) + 1,
                    )
            dropped.delete()


def forget_invitation_identity(*, user_id: int) -> None:
    if not SurveyInvitation.objects.filter(user_id=user_id).exists():
        return
    with transaction.atomic():
        _fence_users([user_id])
        SurveyInvitation.objects.filter(user_id=user_id).delete()

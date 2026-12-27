from celery import shared_task

from discordbot.dm.send import DMRequest, send_dm
from discordbot.models import DMKind
from surveys import internal_client


@shared_task(ignore_result=True, soft_time_limit=240, time_limit=300)
def dispatch_due_surveys() -> dict[str, int]:
    if not internal_client.reconcile():
        return {"planned": 0}
    plans = internal_client.plan_dms()
    counts = {"planned": len(plans)}
    for plan in plans:
        try:
            if internal_client.authorize_dm(plan.survey_claim):
                send_dm(
                    DMRequest(
                        kind=DMKind.POST_EVENT_SURVEY,
                        idempotency_key=plan.idempotency_key,
                        discord_user_id=plan.discord_user_id,
                        recipient_user_id=plan.recipient_user_id,
                        organization_id=plan.organization_id,
                        context={
                            "survey_id": str(plan.survey_id),
                            "purpose": plan.survey_claim.purpose,
                        },
                        survey_claim=plan.survey_claim,
                        content=plan.content,
                        allowed_mentions={"parse": []},
                    )
                )
        finally:
            state = internal_client.finalize_dm(plan.survey_claim) or "unavailable"
            counts[state] = counts.get(state, 0) + 1
    return counts


@shared_task(ignore_result=True, soft_time_limit=320, time_limit=360)
def dispatch_due_exports() -> dict[str, int]:
    return {"dispatched": internal_client.dispatch_exports()}

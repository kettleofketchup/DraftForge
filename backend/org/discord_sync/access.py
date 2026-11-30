from django.contrib.auth.models import AnonymousUser
from django.db.models import Exists, OuterRef, Q

from app.models import CustomUser
from org.models import OrgUser


def is_departed_org_member(
    user: CustomUser | AnonymousUser, org_id: int | None
) -> bool:
    if not user.is_authenticated or org_id is None:
        return False
    return (
        OrgUser.objects.nocache()
        .filter(user_id=user.pk, organization_id=org_id, is_active=False)
        .exists()
    )


def departed_org_ids(user_id: int) -> set[int]:
    return set(
        OrgUser.objects.nocache()
        .filter(user_id=user_id, is_active=False)
        .values_list("organization_id", flat=True)
    )


def not_departed_q(uid: int, org_field: str = "pk") -> Q:
    return Q(
        ~Exists(
            OrgUser.objects.nocache().filter(
                organization_id=OuterRef(org_field), user_id=uid, is_active=False
            )
        )
    )

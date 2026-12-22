from pydantic import BaseModel, ValidationError

from common.internal_client import transport
from surveys.internal_schemas import (
    ReconciliationState,
    SurveyAuthorization,
    SurveyClaimBinding,
    SurveyDMPlan,
    SurveyDMPlans,
    SurveyDMReconciliation,
    SurveyExportsDispatched,
    SurveyReconciled,
)


def _post[Result: BaseModel](
    path: str,
    body: dict[str, object],
    schema: type[Result],
    *,
    timeout: float | None = None,
) -> Result | None:
    response = (
        transport.post(f"/surveys/{path}/", body)
        if timeout is None
        else transport.post(f"/surveys/{path}/", body, timeout=timeout)
    )
    if response is None or response.status_code != 200:
        return None
    try:
        return schema.model_validate(response.json())
    except (ValueError, ValidationError):
        return None


def reconcile() -> bool:
    return _post("reconcile", {"limit": 100}, SurveyReconciled) is not None


def plan_dms() -> tuple[SurveyDMPlan, ...]:
    result = _post("dm-plan", {"limit": 100}, SurveyDMPlans)
    return () if result is None else result.plans


def authorize_dm(binding: SurveyClaimBinding) -> bool:
    result = _post("dm-authorize", binding.model_dump(mode="json"), SurveyAuthorization)
    return result is not None and result.authorized


def finalize_dm(binding: SurveyClaimBinding) -> ReconciliationState | None:
    result = _post(
        "dm-finalize", binding.model_dump(mode="json"), SurveyDMReconciliation
    )
    return None if result is None else result.state


def dispatch_exports() -> int:
    result = _post(
        "export-dispatch", {"limit": 20}, SurveyExportsDispatched, timeout=315
    )
    return 0 if result is None else result.dispatched

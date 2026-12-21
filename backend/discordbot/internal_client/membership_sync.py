from typing import Any, Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError

from common.internal_client import transport as default_transport
from discordbot import membership_schemas as schemas

BASE = "/discord/membership-sync/"
Reply = TypeVar("Reply", bound=BaseModel)


class TransportResponse(Protocol):
    status_code: int

    def json(self) -> Any: ...


class Transport(Protocol):
    def get(
        self, path: str, params: dict[str, Any] | None = None
    ) -> TransportResponse | None: ...
    def post(self, path: str, data: dict[str, Any]) -> TransportResponse | None: ...


class MembershipTransportError(RuntimeError):
    def __init__(self, status: int | None, code: str) -> None:
        self.status: int | None = status
        self.code: str = code
        super().__init__(f"Membership transport failed ({status}): {code}")


class MembershipSyncClient:
    def __init__(self, transport: Transport = default_transport) -> None:
        self.transport: Transport = transport

    def _parse(self, response: TransportResponse | None, model: type[Reply]) -> Reply:
        if response is None:
            raise MembershipTransportError(None, "unavailable")
        try:
            data = response.json()
        except ValueError as exc:
            raise MembershipTransportError(
                response.status_code, "invalid_response"
            ) from exc
        if not 200 <= response.status_code < 300:
            code = (
                data.get("code", "http_error")
                if isinstance(data, dict)
                else "http_error"
            )
            raise MembershipTransportError(
                response.status_code, code if isinstance(code, str) else "http_error"
            )
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise MembershipTransportError(
                response.status_code, "invalid_response"
            ) from exc

    def _post(self, path: str, body: BaseModel, model: type[Reply]) -> Reply:
        return self._parse(
            self.transport.post(BASE + path + "/", body.model_dump(mode="json")), model
        )

    def targets(self, cursor: int = 0) -> schemas.TargetsResponse:
        query = schemas.TargetsRequest(cursor=cursor)
        return self._parse(
            self.transport.get(BASE + "targets/", params=query.model_dump()),
            schemas.TargetsResponse,
        )

    def claim_source(
        self, body: schemas.SourceClaimRequest
    ) -> schemas.SourceClaimResponse:
        return self._post("sources/claim", body, schemas.SourceClaimResponse)

    def heartbeat_source(
        self, body: schemas.SourceHeartbeatRequest
    ) -> schemas.AcceptedResponse:
        return self._post("sources/heartbeat", body, schemas.AcceptedResponse)

    def hint(self, body: schemas.HintRequest) -> schemas.HintResponse:
        return self._post("hints", body, schemas.HintResponse)

    def claim_due(self, body: schemas.ClaimRunsRequest) -> schemas.ClaimRunsResponse:
        return self._post("runs/claim-due", body, schemas.ClaimRunsResponse)

    def stage_page(
        self, run_id: UUID, body: schemas.StagePageRequest
    ) -> schemas.StagePageResponse:
        return self._post(f"runs/{run_id}/pages", body, schemas.StagePageResponse)

    def finalize(
        self, run_id: UUID, body: schemas.FinalizeRequest
    ) -> schemas.FinalizeResponse:
        return self._post(f"runs/{run_id}/finalize", body, schemas.FinalizeResponse)

    def advance(
        self, run_id: UUID, body: schemas.RunLeaseRequest
    ) -> schemas.RunProgress:
        return self._post(f"runs/{run_id}/advance", body, schemas.RunProgress)

    def renew(
        self, run_id: UUID, body: schemas.RunLeaseRequest
    ) -> schemas.RenewResponse:
        return self._post(f"runs/{run_id}/renew", body, schemas.RenewResponse)

    def release(
        self, run_id: UUID, body: schemas.RunLeaseRequest
    ) -> schemas.AcceptedResponse:
        return self._post(f"runs/{run_id}/release", body, schemas.AcceptedResponse)

    def finish(
        self, run_id: UUID, body: schemas.RunLeaseRequest
    ) -> schemas.AcceptedResponse:
        return self._post(f"runs/{run_id}/finish", body, schemas.AcceptedResponse)

    def fail(
        self, run_id: UUID, body: schemas.FailRunRequest
    ) -> schemas.AcceptedResponse:
        return self._post(f"runs/{run_id}/fail", body, schemas.AcceptedResponse)

    def claim_checks(
        self, body: schemas.ClaimChecksRequest
    ) -> schemas.ClaimChecksResponse:
        return self._post("checks/claim", body, schemas.ClaimChecksResponse)

    def results(self, body: schemas.CheckResultsRequest) -> schemas.ApplyCounts:
        return self._post("checks/results", body, schemas.ApplyCounts)

    def sweep(self) -> schemas.SweepResponse:
        return self._post("sweep", schemas.EmptyRequest(), schemas.SweepResponse)

from django.http import Http404
from django.utils import timezone
from django.views.decorators.cache import cache_control
from pydantic import ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.request import Request
from rest_framework.response import Response

from common.internal_api.auth import InternalServiceAuth, IsInternalService
from seasons.models import SeasonNotice
from seasons.notices.plan import (
    StaleAttempt,
    finish_notice,
    plan_notice,
    start_channel,
)
from seasons.notices.schemas import ChannelStartBody, FinishBody, SweepOut
from seasons.notices.sweep import run_sweep

no_store = cache_control(no_store=True, private=True)


@no_store
@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def sweep(request: Request) -> Response:
    swept = SweepOut(notice_ids=run_sweep(timezone.now()))
    return Response(swept.model_dump(mode="json"))


@no_store
@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def plan(request: Request, notice_id: int) -> Response:
    try:
        planned = plan_notice(notice_id)
    except SeasonNotice.DoesNotExist as exc:
        raise Http404 from exc
    return Response(planned.model_dump(mode="json"))


@no_store
@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def channel_start(request: Request, notice_id: int) -> Response:
    try:
        body = ChannelStartBody.model_validate(request.data)
    except ValidationError:
        return Response({"error": "invalid_request"}, status=400)
    try:
        started = start_channel(notice_id, body.attempt_token)
    except SeasonNotice.DoesNotExist as exc:
        raise Http404 from exc
    if not started:
        return Response({"error": "not_started"}, status=409)
    return Response({"ok": True})


@no_store
@api_view(["POST"])
@authentication_classes([InternalServiceAuth])
@permission_classes([IsInternalService])
def finish(request: Request, notice_id: int) -> Response:
    try:
        body = FinishBody.model_validate(request.data)
    except ValidationError:
        return Response({"error": "invalid_request"}, status=400)
    try:
        finish_notice(notice_id, body)
    except SeasonNotice.DoesNotExist as exc:
        raise Http404 from exc
    except StaleAttempt:
        return Response({"error": "stale_attempt"}, status=409)
    return Response({"ok": True})

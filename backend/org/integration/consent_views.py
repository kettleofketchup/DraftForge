from pydantic import TypeAdapter, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from org.api_connections.consent import consent_state, grant_consent, withdraw_consent
from org.api_connections.consent_limits import ConsentLimitError
from org.api_connections.consent_types import ConsentHello, ConsentMessage
from org.api_tokens.auth import gate_consent_request
from org.integration.base import IntegrationAPIView
from org.integration.errors import IntegrationError
from org.integration.parsers import json_body

MESSAGE = TypeAdapter(ConsentMessage)


class ConsentView(IntegrationAPIView):
    def get(self, request: Request, org_id: int) -> Response:
        token = gate_consent_request(request, org_id)
        response = Response(consent_state(token.connection).model_dump(mode="json"))
        response["Cache-Control"] = "no-store"
        return response

    def post(self, request: Request, org_id: int) -> Response:
        token = gate_consent_request(request, org_id)
        try:
            message = MESSAGE.validate_python(json_body(request))
        except ValidationError:
            raise IntegrationError("invalid_payload", 400) from None
        try:
            state = (
                grant_consent(token, message)
                if isinstance(message, ConsentHello)
                else withdraw_consent(token, message.capabilities)
            )
        except ConsentLimitError as exc:
            raise IntegrationError(exc.code, exc.status_code) from None
        response = Response(state.model_dump(mode="json"))
        response["Cache-Control"] = "no-store"
        return response

from collections.abc import Sequence

from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.renderers import BaseRenderer, BrowsableAPIRenderer
from rest_framework.request import Request

from common.site_scope import site_organization_id


class SiteContentNegotiation(DefaultContentNegotiation):
    """An organization's site shows no browsable API: its forms list other rows."""

    def select_renderer(
        self,
        request: Request,
        renderers: Sequence[BaseRenderer],
        format_suffix: str | None = None,
    ) -> tuple[BaseRenderer, str]:
        if site_organization_id(request) is not None:
            renderers = [
                renderer
                for renderer in renderers
                if not isinstance(renderer, BrowsableAPIRenderer)
            ]
        return super().select_renderer(request, renderers, format_suffix)

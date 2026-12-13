"""Django-free transport shared by cached and authoritative member fetches."""

import requests

DISCORD_HTTP_TIMEOUT_S = 10
DISCORD_MAX_RETRY_AFTER_S = 10.0


def _retry_after_s(response: requests.Response) -> float | None:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and body.get("retry_after") is not None:
        try:
            return float(body["retry_after"])
        except (TypeError, ValueError):
            pass
    header = response.headers.get("Retry-After")
    if header is None:
        return None
    try:
        return float(header)
    except ValueError:
        return None


def member_page_params(after: str | None, limit: int) -> dict[str, int | str]:
    params: dict[str, int | str] = {"limit": limit}
    if after:
        params["after"] = after
    return params


def get_response(
    url: str,
    headers: dict[str, str],
    params: dict[str, int | str] | None = None,
    *,
    timeout: float = DISCORD_HTTP_TIMEOUT_S,
) -> requests.Response:
    return requests.get(url, headers=headers, params=params, timeout=timeout)

"""Shared authorization for explicit Shopware Stage pilot markers."""
from django.middleware.csrf import CsrfViewMiddleware


_STAGE_UI_ORIGIN = "https://stagewarehub.automatonsoft.de"


def stage_admin_with_csrf(request) -> bool:
    session = getattr(request, "session", {})
    if (session.get("role") != "admin" or session.get("auth_source") != "backend_token_bridge"
            or not str(session.get("user") or "").strip() or request.headers.get("Origin") != _STAGE_UI_ORIGIN):
        return False
    original = request._request
    middleware = CsrfViewMiddleware(lambda _request: None)
    middleware.process_request(original)
    return middleware.process_view(original, stage_admin_with_csrf, (), {}) is None

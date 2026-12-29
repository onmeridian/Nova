"""Hand a provider's redirect to Nova's web app, where the signed-in person finishes it.

The provider's redirect reaches the API without a session, so the API alone cannot
tell who is holding the browser. It therefore completes nothing: the web app sends
the values back with the person's sign-in, and they must match who started.
"""

from urllib.parse import urlencode

from fastapi.responses import RedirectResponse

from nova.settings import settings


def finish_in_nova(provider: str, frontend_origin: str | None, **values: str | None) -> RedirectResponse:
    base = (frontend_origin or settings.FRONTEND_URL).rstrip("/")
    # After "#" the values stay in the browser: no server log or Referer header sees them.
    fragment = urlencode({"provider": provider, **{key: value for key, value in values.items() if value}})
    return RedirectResponse(
        f"{base}/oauth/finish#{fragment}",
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )

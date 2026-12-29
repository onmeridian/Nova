# Security headers

The API sends its own headers (`nova/api/middleware/security_headers.py`). The website is served by its hosting,
not by this backend, so the hosting (gateway, CDN or web server) must send these with every page:

| Header | Value |
| --- | --- |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Permissions-Policy` | `camera=(), geolocation=(), payment=(), usb=()` |
| `X-Frame-Options` | `DENY`, but not on `/embed` and `/embed/*` |
| `Content-Security-Policy` | start with `frame-ancestors 'none'; base-uri 'self'; object-src 'none'`, but not on `/embed` and `/embed/*` |

`/embed` is the chat window that customers put on their own sites, so it must stay allowed in frames.

A stricter `Content-Security-Policy` that also limits scripts needs a trial first: send it as
`Content-Security-Policy-Report-Only` and use every page once. The site needs its inline theme script, Google
Fonts, blob addresses for downloads and the code editor's workers, and a WebSocket to the API.

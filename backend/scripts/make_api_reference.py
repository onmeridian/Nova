"""Write docs/API_REFERENCE.md from the routes the backend really has.

    .venv/Scripts/python scripts/make_api_reference.py      (from backend/)

Run it after adding or changing a route; tests/test_reported_remaining.py fails while the guide is out of date.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
GUIDE = BACKEND / "docs" / "API_REFERENCE.md"
_SOCKET = re.compile(r"@router\.websocket\(\"([^\"]+)\"\)")

INTRO = """# API reference

Written by `scripts/make_api_reference.py` from the backend's own routes. Do not edit it by hand: change the
route and run the script again. How the web app uses the API is in [FRONTEND_INTEGRATION.md](FRONTEND_INTEGRATION.md).

- **Address:** `http://localhost:5000` on a development machine. The website calls the same paths on its own address.
- **Sign-in:** `POST /api/auth/login` returns an access token. Send it as `Authorization: Bearer <token>` to
  every route marked with a lock (🔒).
- **Errors:** `{"detail": "..."}` with a 4xx or 5xx status. `detail` can be an object with `code` and `message`.
- **Try it:** a development server also shows every field at `/docs`. The live site does not.
- `*` marks a required field.
"""


def _type(schema: dict) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[1]
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return " or ".join(dict.fromkeys(_type(option) for option in options))
    if schema.get("enum"):
        return " / ".join(f'"{value}"' for value in schema["enum"])
    if "const" in schema:
        return f'"{schema["const"]}"'
    if schema.get("type") == "array":
        return f"list of {_type(schema.get('items') or {})}"
    if schema.get("format") == "binary" or schema.get("contentMediaType"):
        return "file"
    return schema.get("type") or "any"


def _fields(schema: dict, components: dict) -> str:
    name = schema.get("$ref", "").rsplit("/", 1)[-1]
    schema = components.get(name, schema)
    required = set(schema.get("required") or [])
    shown = [f"`{field}`{'*' if field in required else ''} ({_type(spec)})"
             for field, spec in (schema.get("properties") or {}).items()]
    return ", ".join(shown) or _type(schema)


def _operation(method: str, path: str, spec: dict, components: dict) -> list[str]:
    text = " ".join((spec.get("description") or spec.get("summary") or "").split("\n\n")[0].split())
    lines = [f"### `{method.upper()} {path}`{' 🔒' if spec.get('security') else ''}", "", text, ""]
    asked = [p for p in spec.get("parameters") or [] if p["in"] in ("query", "header")]
    for place in ("query", "header"):
        found = [f"`{p['name']}`{'*' if p.get('required') else ''} ({_type(p.get('schema') or {})})"
                 for p in asked if p["in"] == place]
        if found:
            lines.append(f"- {place.capitalize()}: {', '.join(found)}")
    for kind, content in ((spec.get("requestBody") or {}).get("content") or {}).items():
        label = {"application/json": "JSON body", "multipart/form-data": "Form with files"}.get(kind, "Form")
        lines.append(f"- {label}: {_fields(content.get('schema') or {}, components)}")
    for status, answer in (spec.get("responses") or {}).items():
        schema = ((answer.get("content") or {}).get("application/json") or {}).get("schema")
        if status.startswith("2") and schema and (schema.get("$ref") or schema.get("items")):
            item = schema.get("items") or schema
            start = "a list of items with " if schema.get("items") else ""
            lines.append(f"- Returns: {start}{_fields(item, components)}")
    return [*lines, ""]


def sockets() -> list[str]:
    routes = (BACKEND / "nova" / "api" / "routes").rglob("*.py")
    return sorted(path for file in routes for path in _SOCKET.findall(file.read_text(encoding="utf-8")))


def build(schema: dict) -> str:
    components = (schema.get("components") or {}).get("schemas") or {}
    groups: dict[str, list[str]] = {}
    for path, methods in schema["paths"].items():
        for method, spec in methods.items():
            if method == "options":
                continue
            group = (spec.get("tags") or ["Nova Code" if path.startswith("/api/code") else "Health"])[0]
            groups.setdefault(group, []).extend(_operation(method, path, spec, components))
    parts = [INTRO]
    for group, lines in groups.items():
        parts.append("\n".join([f"## {group}", "", *lines]))
    parts.append("\n".join([
        "## Live updates (WebSocket)", "",
        "Get a ticket with `POST /api/auth/ws-ticket` and connect with `?ticket=...`. A ticket works once.", "",
        *[f"- `{path}`" for path in sockets()], "",
    ]))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(parts))


def main() -> None:
    sys.path.insert(0, str(BACKEND))
    from main import app

    GUIDE.write_text(build(app.openapi()), encoding="utf-8", newline="\n")
    print(f"Wrote {GUIDE}")


if __name__ == "__main__":
    main()

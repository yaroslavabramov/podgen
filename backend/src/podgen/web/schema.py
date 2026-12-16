"""Describe the browser middleware in the same OpenAPI document as the handlers."""

from .context import SESSION_COOKIE


def describe_browser(app, *, hosted):
    schema = app.openapi()
    if hosted:
        schema["components"].setdefault("securitySchemes", {})["Session"] = {
            "type": "apiKey",
            "in": "cookie",
            "name": SESSION_COOKIE,
            "description": "Set by the same-origin OIDC callback. Do not read from JavaScript.",
        }
    for path, operations in schema["paths"].items():
        if not path.startswith("/api/"):
            continue
        for method, operation in operations.items():
            if hosted and path not in ("/api/auth/login", "/api/auth/callback"):
                operation["security"] = [{"Session": []}]
            if method in ("get", "head"):
                continue
            parameters = operation.setdefault("parameters", [])
            parameters.append(
                {
                    "in": "header",
                    "name": "X-Podgen-CSRF",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "The current csrf_token from GET /api/session.",
                }
            )
            if hosted:
                parameters.append(
                    {
                        "in": "header",
                        "name": "Origin",
                        "required": True,
                        "description": "Sent by the browser. Must exactly match the configured site.",
                        "schema": {"type": "string", "format": "uri"},
                    }
                )
            for param in list(parameters):
                if param["name"] == "X-Podgen-Quote":
                    if not hosted:
                        parameters.remove(param)
                    elif path.endswith("/start"):
                        param["required"] = True
                        param["schema"] = {"type": "string", "pattern": "^[a-f0-9]{64}$"}

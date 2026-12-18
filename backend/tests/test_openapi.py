import httpx
import pytest

from app.api.openapi import OPENAPI_TAGS
from app.main import app

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head"}


@pytest.mark.asyncio
async def test_swagger_and_openapi_endpoints_served():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        docs_res = await client.get("/docs")
        assert docs_res.status_code == 200
        assert "swagger-ui" in docs_res.text.lower()

        redoc_res = await client.get("/redoc")
        assert redoc_res.status_code == 200
        assert "redoc" in redoc_res.text.lower()

        schema_res = await client.get("/openapi.json")
        assert schema_res.status_code == 200
        schema = schema_res.json()
        assert schema["openapi"].startswith("3.1.")
        assert schema["info"]["title"]
        assert schema["info"]["description"]


def test_every_endpoint_has_complete_swagger_documentation():
    schema = app.openapi()
    declared_tags = {tag["name"] for tag in OPENAPI_TAGS}
    schema_tags = {tag["name"] for tag in schema.get("tags", [])}
    assert schema_tags == declared_tags

    paths = schema["paths"]
    assert len(paths) >= 25

    for path, path_item in paths.items():
        for method, operation in path_item.items():
            if method.lower() not in HTTP_METHODS:
                continue

            assert operation.get("summary"), f"Missing summary on {method.upper()} {path}"
            assert operation.get("description"), f"Missing description on {method.upper()} {path}"

            tags = operation.get("tags") or []
            assert tags, f"Missing tags on {method.upper()} {path}"
            assert "default" not in tags, f"Endpoint {method.upper()} {path} uses 'default' tag"
            assert set(tags).issubset(declared_tags), (
                f"Undeclared tag on {method.upper()} {path}: {tags}"
            )

            for param in operation.get("parameters", []):
                assert param.get("description"), (
                    f"Missing description on param '{param['name']}' of {method.upper()} {path}"
                )

            if "{" in path:
                assert "404" in operation.get("responses", {}), (
                    f"Missing 404 response doc on {method.upper()} {path}"
                )


def test_streaming_and_binary_responses_documented():
    schema = app.openapi()
    paths = schema["paths"]

    # SSE endpoints document text/event-stream
    events_200 = paths["/api/events"]["get"]["responses"]["200"]
    assert "text/event-stream" in events_200["content"]

    chat_200 = paths["/api/conversations/{conversation_id}/messages"]["post"]["responses"]["200"]
    assert "text/event-stream" in chat_200["content"]
    assert "503" in paths["/api/conversations/{conversation_id}/messages"]["post"]["responses"]

    # Binary artifact endpoints document file responses
    for artifact_path in (
        "/api/artifacts/{artifact_id}",
        "/api/artifacts/{artifact_id}/download",
    ):
        resp_200 = paths[artifact_path]["get"]["responses"]["200"]
        assert "application/octet-stream" in resp_200["content"]
        assert resp_200["content"]["application/octet-stream"]["schema"]["format"] == "binary"
        assert "400" in paths[artifact_path]["get"]["responses"]
        assert "404" in paths[artifact_path]["get"]["responses"]

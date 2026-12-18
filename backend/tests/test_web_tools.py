import json
import socket

import httpx
import pytest

from app.agent.tools.web import (
    SSRFBlockedError,
    _safe_fetch_bytes,
    fetch_url,
    validate_public_url,
    web_search,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "blocked_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file.txt",
        "javascript:alert(1)",
        "http://127.0.0.1:8000/api/health",
        "http://localhost:5432/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/",
        "http://host.docker.internal:11434/",
        "http://searxng:8080/search?q=test&format=json",
        "http://postgres:5432/",
    ],
)
async def test_ssrf_blocks_private_and_internal_urls(blocked_url: str):
    with pytest.raises(SSRFBlockedError):
        await validate_public_url(blocked_url)

    tool_out = json.loads(await fetch_url.ainvoke({"url": blocked_url}))
    assert tool_out["blocked"] is True
    assert "error" in tool_out


@pytest.mark.asyncio
async def test_ssrf_blocks_redirect_to_private_ip(monkeypatch: pytest.MonkeyPatch):
    async def fake_validate(url: str) -> str:
        if "127.0.0.1" in url:
            raise SSRFBlockedError("Blocked non-public IP address '127.0.0.1'.")
        return url

    monkeypatch.setattr("app.agent.tools.web.validate_public_url", fake_validate)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:8000/secret"})

    transport = httpx.MockTransport(handler)
    with pytest.raises(SSRFBlockedError):
        await _safe_fetch_bytes("https://public.example.com/start", transport=transport)


@pytest.mark.asyncio
async def test_fetch_url_extracts_html_and_truncates(monkeypatch: pytest.MonkeyPatch):
    sample_html = b"""
    <!doctype html>
    <html>
      <head><title>FastAPI Personal Agent Guide</title></head>
      <body>
        <nav>Skip menu</nav>
        <article>
          <h1>Building a Personal Agent</h1>
          <p>FastAPI combined with LangGraph and Postgres pgvector makes a clean stack.</p>
          <p>Self-hosted SearXNG provides private web search without external API keys.</p>
        </article>
      </body>
    </html>
    """

    async def fake_safe_fetch(url: str, **_kwargs):
        return url, "text/html", sample_html

    monkeypatch.setattr("app.agent.tools.web._safe_fetch_bytes", fake_safe_fetch)

    result = json.loads(
        await fetch_url.ainvoke({"url": "https://example.com/article", "max_chars": 1000})
    )
    assert "error" not in result
    assert result["title"] == "Building a Personal Agent"
    assert "LangGraph" in result["content"]
    assert result["truncated"] is False

    # Test truncation on long plain text
    long_text = ("alpha " * 300).encode()

    async def fake_long_fetch(url: str, **_kwargs):
        return url, "text/plain", long_text

    monkeypatch.setattr("app.agent.tools.web._safe_fetch_bytes", fake_long_fetch)
    trunc_res = json.loads(
        await fetch_url.ainvoke({"url": "https://example.com/long.txt", "max_chars": 500})
    )
    assert trunc_res["truncated"] is True
    assert len(trunc_res["content"]) <= 503


@pytest.mark.asyncio
async def test_validate_public_url_allows_public_dns(monkeypatch: pytest.MonkeyPatch):
    class FakeLoop:
        async def getaddrinfo(self, host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr("app.agent.tools.web.asyncio.get_running_loop", lambda: FakeLoop())
    validated = await validate_public_url("https://example.com/docs")
    assert validated == "https://example.com/docs"


@pytest.mark.asyncio
async def test_web_search_live_searxng():
    result = json.loads(await web_search.ainvoke({"query": "fastapi python", "num_results": 3}))
    assert "error" not in result
    assert result["query"] == "fastapi python"
    assert isinstance(result["results"], list)
    assert len(result["results"]) <= 3
    if result["results"]:
        first = result["results"][0]
        assert "title" in first and "url" in first

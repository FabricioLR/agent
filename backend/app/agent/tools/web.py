import asyncio
import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from langchain_core.tools import BaseTool, tool

from app.config import get_settings

MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB
REQUEST_TIMEOUT_SECONDS = 15.0
USER_AGENT = "PersonalAgent/0.1 (+self-hosted-research)"

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain"}
BLOCKED_SUFFIXES = (".local", ".internal", ".localhost")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")


class SSRFBlockedError(ValueError):
    """Raised when a URL fails SSRF safety validation."""


def _is_public_ip(raw_ip: str) -> bool:
    ip = ipaddress.ip_address(raw_ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def validate_public_url(url: str) -> str:
    """Validate scheme, hostname, and resolved IP addresses to prevent SSRF."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Blocked URL scheme '{parsed.scheme}'. Only http/https allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFBlockedError("URL must include a hostname.")

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(BLOCKED_SUFFIXES):
        raise SSRFBlockedError(f"Blocked internal/local hostname '{hostname}'.")

    # Reject raw IP literals that are non-public immediately
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        if not _is_public_ip(hostname):
            raise SSRFBlockedError(f"Blocked non-public IP address '{hostname}'.")
        return url.strip()

    # Resolve DNS and verify every returned address is strictly public
    loop = asyncio.get_running_loop()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = await loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    if not infos:
        raise SSRFBlockedError(f"Hostname '{hostname}' resolved to no addresses.")

    for _family, _type, _proto, _canon, sockaddr in infos:
        ip_str = sockaddr[0]
        if not _is_public_ip(ip_str):
            raise SSRFBlockedError(
                f"Blocked hostname '{hostname}' resolving to non-public IP '{ip_str}'."
            )

    return url.strip()


async def _safe_fetch_bytes(
    url: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str, bytes]:
    current_url = await validate_public_url(url)

    async with httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT_SECONDS,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
        transport=transport,
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            async with client.stream("GET", current_url) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise ValueError(f"Redirect HTTP {resp.status_code} missing Location.")
                    next_url = urljoin(current_url, location)
                    current_url = await validate_public_url(next_url)
                    continue

                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_RESPONSE_BYTES:
                        raise ValueError(
                            f"Response exceeded {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB limit."
                        )
                    chunks.append(chunk)
                return current_url, content_type, b"".join(chunks)

    raise ValueError(f"Exceeded maximum redirects ({MAX_REDIRECTS}).")


def _extract_html_title(html: str) -> str | None:
    meta = trafilatura.extract_metadata(html)
    if meta and meta.title:
        return str(meta.title).strip()
    match = TITLE_RE.search(html)
    if match:
        return " ".join(TAG_RE.sub("", match.group(1)).split()).strip() or None
    return None


def _extract_text_from_html(html: str) -> str:
    extracted = trafilatura.extract(
        html,
        include_links=True,
        include_tables=True,
        include_comments=False,
    )
    if extracted and extracted.strip():
        return extracted.strip()
    # Lightweight fallback for very small HTML pages
    without_scripts = re.sub(
        r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.IGNORECASE | re.DOTALL
    )
    plain = " ".join(TAG_RE.sub(" ", without_scripts).split())
    return plain.strip()


@tool
async def web_search(
    query: str,
    num_results: int = 5,
    categories: str | None = None,
) -> str:
    """Search the web via self-hosted SearXNG and return titles, URLs, and snippets."""
    cleaned_query = query.strip()
    if not cleaned_query:
        return json.dumps({"error": "Search query cannot be empty."})

    limit = max(1, min(num_results, 10))
    settings = get_settings()
    endpoint = f"{settings.searxng_url.rstrip('/')}/search"
    params: dict[str, Any] = {"q": cleaned_query, "format": "json"}
    if categories and categories.strip():
        params["categories"] = categories.strip()

    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
            resp = await client.get(endpoint, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        return json.dumps({"error": f"SearXNG search failed: {exc}"})

    raw_results = payload.get("results", [])
    results: list[dict[str, str]] = []
    for item in raw_results[:limit]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        results.append(
            {
                "title": str(item.get("title") or url).strip(),
                "url": url,
                "snippet": str(item.get("content") or "").strip(),
                "engine": str(item.get("engine") or "").strip(),
            }
        )

    return json.dumps({"query": cleaned_query, "count": len(results), "results": results})


@tool
async def fetch_url(url: str, max_chars: int = 12000) -> str:
    """Fetch a public http(s) webpage and extract clean readable text (SSRF-protected)."""
    limit = max(500, min(max_chars, 30000))
    try:
        final_url, content_type, raw_bytes = await _safe_fetch_bytes(url)
    except SSRFBlockedError as exc:
        return json.dumps({"error": str(exc), "blocked": True})
    except Exception as exc:
        return json.dumps({"error": f"Failed to fetch URL: {exc}"})

    decoded = raw_bytes.decode("utf-8", errors="replace")
    title: str | None = None

    if content_type in ("", "text/html", "application/xhtml+xml"):
        title = _extract_html_title(decoded)
        content = _extract_text_from_html(decoded)
    elif content_type.startswith("text/") or content_type in (
        "application/json",
        "application/xml",
    ):
        content = decoded.strip()
    else:
        return json.dumps(
            {
                "error": (
                    f"Unsupported content type '{content_type}'. Only HTML, text, or JSON allowed."
                ),
                "final_url": final_url,
            }
        )

    truncated = len(content) > limit
    if truncated:
        content = content[:limit].rstrip() + "..."

    return json.dumps(
        {
            "url": url.strip(),
            "final_url": final_url,
            "title": title,
            "content_type": content_type or "text/html",
            "truncated": truncated,
            "content": content,
        }
    )


WEB_TOOLS: list[BaseTool] = [web_search, fetch_url]

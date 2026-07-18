"""
Integration test for the whole stack as deployed: every capability reached
through the mcphub gateway (http://localhost:8800/mcp) with bearer auth.

Verifies, end to end:
  * the gateway refuses unauthenticated requests (401)
  * all 17 merged tools are advertised (search + static fetch + JS fetch)
  * web search works            (web-search-searxng_web_search)
  * static HTML->markdown works (fetch-fetch_markdown)
  * JS-rendered fetch works      (fetch-js-md, via crawl4ai/Chromium)

Requires the stack to be running (`docker compose up -d`). The bearer token is
read from mcphub/mcp_settings.json automatically; override with env vars:
    STACK_MCP_URL          (default http://localhost:8800/mcp)
    MCPHUB_BEARER_TOKEN    (default: bearerKeys[0].token from mcp_settings.json)

Run:
    pip install pytest mcp        # Python 3.10+
    pytest tests/test_stack.py -v
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
try:  # SDK >= 1.x renamed this; keep a fallback for older versions
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    from mcp.client.streamable_http import (
        streamablehttp_client as streamable_http_client,
    )

# Newer SDKs take an httpx client (for auth headers); older ones took headers=.
_USE_HTTP_CLIENT = "http_client" in inspect.signature(streamable_http_client).parameters

MCP_URL = os.environ.get("STACK_MCP_URL", "http://localhost:8800/mcp")
SETTINGS = Path(__file__).resolve().parent.parent / "mcphub" / "mcp_settings.json"

HTML_URL = "https://example.com"

EXPECTED_TOOLS = {
    # web-search (mcp-searxng)
    "web-search-searxng_web_search",
    "web-search-web_url_read",
    "web-search-searxng_search_suggestions",
    "web-search-searxng_instance_info",
    # fetch (static, zcaceres/fetch-mcp)
    "fetch-fetch_html", "fetch-fetch_markdown", "fetch-fetch_txt",
    "fetch-fetch_json", "fetch-fetch_readable", "fetch-fetch_youtube_transcript",
    # fetch-js (crawl4ai)
    "fetch-js-md", "fetch-js-html", "fetch-js-crawl", "fetch-js-execute_js",
    "fetch-js-screenshot", "fetch-js-pdf", "fetch-js-ask",
}


def _bearer():
    tok = os.environ.get("MCPHUB_BEARER_TOKEN")
    if tok:
        return tok
    if SETTINGS.exists():
        keys = json.loads(SETTINGS.read_text(encoding="utf-8")).get("bearerKeys", [])
        if keys:
            return keys[0]["token"]
    return None


BEARER = _bearer()
HEADERS = {"Authorization": f"Bearer {BEARER}"} if BEARER else {}

pytestmark = pytest.mark.skipif(
    BEARER is None,
    reason="no mcphub bearer token (set MCPHUB_BEARER_TOKEN or provide mcphub/mcp_settings.json)",
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
async def _run(action):
    """Open an authenticated session to the gateway and run `action(session)`."""
    if _USE_HTTP_CLIENT:
        async with httpx.AsyncClient(headers=HEADERS) as client:
            async with streamable_http_client(MCP_URL, http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await action(session)
    else:
        async with streamable_http_client(MCP_URL, headers=HEADERS) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await action(session)


def list_tools():
    return asyncio.run(_run(lambda s: s.list_tools()))


def call(name, **arguments):
    return asyncio.run(_run(lambda s: s.call_tool(name, arguments)))


def text_of(result):
    assert not result.isError, f"tool returned an error: {result.content}"
    assert result.content, "tool returned no content"
    return "\n".join(
        c.text for c in result.content if getattr(c, "type", None) == "text"
    )


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
def test_gateway_requires_auth():
    """An unauthenticated request to the gateway must be rejected."""
    req = urllib.request.Request(
        MCP_URL, method="POST",
        data=b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
        headers={"Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=10)
    assert exc.value.code in (401, 403)


def test_lists_all_tools():
    names = {t.name for t in list_tools().tools}
    missing = EXPECTED_TOOLS - names
    assert not missing, f"missing tools: {missing}"


def test_web_search():
    body = text_of(call("web-search-searxng_web_search", query="example domain"))
    assert body.strip()                      # SearXNG returned something


def test_static_fetch_markdown():
    body = text_of(call("fetch-fetch_markdown", url=HTML_URL))
    assert "example domain" in body.lower()


def test_js_fetch_markdown():
    body = text_of(call("fetch-js-md", url=HTML_URL))   # crawl4ai / Chromium
    assert "example domain" in body.lower()

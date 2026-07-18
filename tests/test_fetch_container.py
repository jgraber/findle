"""
Minimal pytest suite for the `fetch` container
(zcaceres/fetch-mcp wrapped by supergateway as streamable-HTTP MCP).

Exercises every tool the server exposes:
    fetch_html, fetch_markdown, fetch_txt, fetch_json,
    fetch_readable, fetch_youtube_transcript

Run:
    pip install pytest mcp          # needs Python 3.10+
    pytest tests/test_fetch_container.py

By default the suite starts the built image (findle-fetch:latest) on a
throwaway port and removes it afterwards. To point at an already-running endpoint
instead (e.g. one you exposed yourself), set FETCH_MCP_URL:
    FETCH_MCP_URL=http://localhost:8080/mcp pytest tests/test_fetch_container.py
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time

import pytest
from mcp import ClientSession
try:  # SDK >= 1.x renamed this; keep a fallback for older versions
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    from mcp.client.streamable_http import (
        streamablehttp_client as streamable_http_client,
    )

IMAGE = "findle-fetch:latest"
HOST_PORT = 18080
SELFSTART_URL = f"http://localhost:{HOST_PORT}/mcp"

# Public, stable targets. The server blocks private/loopback URLs (SSRF guard),
# so these must be real external hosts.
HTML_URL = "https://example.com"
JSON_URL = "https://raw.githubusercontent.com/zcaceres/fetch-mcp/main/package.json"
YOUTUBE_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

EXPECTED_TOOLS = {
    "fetch_html", "fetch_markdown", "fetch_txt",
    "fetch_json", "fetch_readable", "fetch_youtube_transcript",
}


# --------------------------------------------------------------------------- #
# Connection / lifecycle
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def mcp_url():
    """Reuse FETCH_MCP_URL if set, else run the built image on a temp port."""
    url = os.environ.get("FETCH_MCP_URL")
    if url:
        _wait_ready(url)
        yield url
        return

    cid = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", f"{HOST_PORT}:8080", IMAGE],
        text=True,
    ).strip()
    try:
        _wait_ready(SELFSTART_URL)
        yield SELFSTART_URL
    finally:
        subprocess.run(
            ["docker", "rm", "-f", cid],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )


def _wait_ready(url, timeout=60.0):
    """Poll until the MCP server answers an initialize + list_tools handshake."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            asyncio.run(_list_tools(url))
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.0)
    raise RuntimeError(f"MCP endpoint not ready at {url}: {last}")


async def _list_tools(url):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await session.list_tools()


async def _call(url, name, arguments):
    async with streamable_http_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await session.call_tool(name, arguments)


def call(endpoint, name, **arguments):
    return asyncio.run(_call(endpoint, name, arguments))


def text_of(result):
    """Flatten a CallToolResult's text blocks; fail loudly on tool errors."""
    assert not result.isError, f"tool returned an error: {result.content}"
    assert result.content, "tool returned no content"
    return "\n".join(
        c.text for c in result.content if getattr(c, "type", None) == "text"
    )


# --------------------------------------------------------------------------- #
# Tests — one per tool, plus a discovery check
# --------------------------------------------------------------------------- #
def test_lists_all_tools(mcp_url):
    names = {t.name for t in asyncio.run(_list_tools(mcp_url)).tools}
    assert EXPECTED_TOOLS <= names, f"missing tools: {EXPECTED_TOOLS - names}"


def test_fetch_html(mcp_url):
    body = text_of(call(mcp_url, "fetch_html", url=HTML_URL))
    assert "<html" in body.lower()              # raw, unconverted HTML
    assert "example domain" in body.lower()


def test_fetch_markdown(mcp_url):
    body = text_of(call(mcp_url, "fetch_markdown", url=HTML_URL))
    assert "<html" not in body.lower()          # converted, not raw HTML
    assert "example domain" in body.lower()


def test_fetch_txt(mcp_url):
    body = text_of(call(mcp_url, "fetch_txt", url=HTML_URL))
    assert "<html" not in body.lower()          # tags stripped
    assert "example domain" in body.lower()


def test_fetch_json(mcp_url):
    body = text_of(call(mcp_url, "fetch_json", url=JSON_URL))
    data = json.loads(body)                      # must be valid JSON
    assert data["name"] == "mcp-fetch-server"


def test_fetch_readable(mcp_url):
    body = text_of(call(mcp_url, "fetch_readable", url=HTML_URL))
    assert body.strip()                          # Readability extracted something


@pytest.mark.xfail(
    reason="YouTube frequently blocks datacenter IPs or the video lacks captions",
    strict=False,
)
def test_fetch_youtube_transcript(mcp_url):
    body = text_of(call(mcp_url, "fetch_youtube_transcript", url=YOUTUBE_URL))
    assert body.strip()

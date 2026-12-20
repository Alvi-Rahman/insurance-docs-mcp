"""Exercise a running server over HTTP the way ChatGPT does.

    python scripts/smoke_test.py --url http://localhost:8000/mcp
    python scripts/smoke_test.py --url https://your-host/mcp --token "$ACCESS_TOKEN"

With a token, it also checks that the server rejects requests without one and
publishes OAuth protected-resource metadata for ChatGPT to discover.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from urllib.parse import urlsplit

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def run(url: str, token: str | None, expect_ids: list[str], forbid_ids: list[str]) -> None:
    base = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    async with httpx2.AsyncClient() as plain:
        health = await plain.get(base + "/healthz")
        print("healthz:", health.status_code, health.text)
        if token:
            path = urlsplit(url).path
            meta = await plain.get(f"{base}/.well-known/oauth-protected-resource{path}")
            print("protected-resource metadata:", meta.status_code, meta.text[:200])
            assert meta.status_code == 200, "ChatGPT needs this to find your OAuth provider"
            anon = await plain.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                                    headers={"Accept": "application/json, text/event-stream"})
            print("no token:", anon.status_code, anon.headers.get("www-authenticate", ""))
            assert anon.status_code == 401

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            tools = (await client.list_tools()).tools
            print("tools:", [t.name for t in tools])
            found = await client.call_tool("search", {"query": "statement of values"})
            ids = [r["id"] for r in found.structured_content["results"]]
            print("search ids:", ids)
            for i in expect_ids:
                assert i in ids, f"expected {i}"
            for i in forbid_ids:
                assert i not in ids, f"{i} belongs to another organisation"
                denied = await client.call_tool("extract_sov", {"document_id": i})
                assert denied.is_error, f"{i} should be invisible"
            if ids:
                sov_ids = [i for i in ids if i.startswith("sov")]
                if sov_ids:
                    check = await client.call_tool("validate_sov", {"document_id": sov_ids[0]})
                    print("validate:", json.dumps(check.structured_content)[:300])
    print("SMOKE TEST PASSED")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8000/mcp")
    p.add_argument("--token")
    p.add_argument("--expect", nargs="*", default=["sov-northwind-2027"])
    p.add_argument("--forbid", nargs="*", default=["sov-acme"])
    a = p.parse_args()
    asyncio.run(run(a.url, a.token, a.expect, a.forbid))


if __name__ == "__main__":
    main()

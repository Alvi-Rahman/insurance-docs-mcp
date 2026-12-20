import pytest
from mcp import Client

from insurance_docs_mcp.server import build_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def test_tools_are_read_only():
    async with Client(build_server()) as client:
        tools = (await client.list_tools()).tools
        names = {t.name for t in tools}
        assert {"search", "fetch", "extract_sov", "validate_sov", "portfolio_summary", "extract_slip_terms"} <= names
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)


async def test_search_only_returns_own_org():
    async with Client(build_server()) as client:
        result = await client.call_tool("search", {"query": "statement of values"})
        ids = {r["id"] for r in result.structured_content["results"]}
        assert "sov-northwind-2027" in ids
        assert "sov-acme" not in ids


async def test_other_org_document_is_invisible():
    async with Client(build_server()) as client:
        result = await client.call_tool("extract_sov", {"document_id": "sov-acme"})
        assert result.is_error


async def test_extract_and_validate():
    async with Client(build_server()) as client:
        extracted = await client.call_tool("extract_sov", {"document_id": "sov-northwind-2027"})
        assert extracted.structured_content["location_count"] == 10
        validated = await client.call_tool("validate_sov", {"document_id": "sov-northwind-2027"})
        assert validated.structured_content["issue_count"] == 3


async def test_wrong_document_type_is_explained():
    async with Client(build_server()) as client:
        result = await client.call_tool("extract_slip_terms", {"document_id": "sov-harbour"})
        assert result.is_error
        assert "statement of values" in result.content[0].text


async def test_fetch_slip_text():
    async with Client(build_server()) as client:
        result = await client.call_tool("fetch", {"id": "slip-harbour"})
        assert "[Page 2]" in result.structured_content["text"]

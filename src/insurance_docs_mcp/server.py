"""MCP server for insurance statements of values and slips.

Connect it to ChatGPT developer mode (or any MCP client) over Streamable HTTP
at /mcp. All tools are read-only.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

from . import auth, slips, sov, store

log = logging.getLogger("insurance_docs_mcp")

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = """Tools for reading insurance submissions: statements of values (SOVs) and property slips.
Use `search` to find documents, then `extract_sov`, `validate_sov`, `portfolio_summary` or
`extract_slip_terms`. Every extracted value carries its source (sheet row and cell, or slip page
and line). Quote those sources when you report numbers, and say when a value was computed rather
than read. Do not guess values the tools did not return."""


def public_base_url() -> str:
    # RENDER_EXTERNAL_URL is set automatically on Render, so the blueprint needs no manual URL.
    url = os.environ.get("PUBLIC_BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://localhost:8000"
    return url.rstrip("/")


def _org() -> str:
    try:
        org = auth.current_org()
    except PermissionError as exc:
        raise ToolError(str(exc)) from exc
    if not org:
        raise ToolError("Your token has no organisation claim, so no documents are available.")
    return org


def _get(doc_id: str) -> store.Document:
    try:
        return store.get_document(doc_id, _org())
    except store.DocumentNotFound as exc:
        raise ToolError(f"{exc} Use `search` to list the documents you can read.") from exc


def _load_sov(doc: store.Document) -> sov.SovResult:
    try:
        return sov.extract_sov(doc.path)
    except ValueError as exc:
        raise ToolError(f"Could not read '{doc.id}' as a statement of values: {exc}") from exc


def _doc_url(doc: store.Document) -> str:
    return f"{public_base_url()}/documents/{doc.id}"


def _require(doc_id: str, kind: str) -> store.Document:
    doc = _get(doc_id)
    if doc.kind != kind:
        names = {"sov": "statement of values", "slip": "slip"}
        raise ToolError(f"'{doc_id}' is a {names[doc.kind]}, not a {names[kind]}. Use the matching tool.")
    return doc


def build_server() -> MCPServer:
    verifier = None
    auth_settings = None
    if auth.auth_enabled():
        issuer = os.environ["AUTH_ISSUER"]
        audience = os.environ.get("AUTH_AUDIENCE", public_base_url() + "/mcp")
        verifier = auth.JWTVerifier(issuer=issuer, audience=audience, jwks_url=os.environ.get("AUTH_JWKS_URL"))
        auth_settings = AuthSettings(
            issuer_url=issuer,
            resource_server_url=audience,
            required_scopes=[auth.REQUIRED_SCOPE] if auth.REQUIRED_SCOPE else None,
        )

    mcp = MCPServer(
        name="insurance-docs",
        title="Insurance Documents",
        instructions=INSTRUCTIONS,
        version="0.1.0",
        token_verifier=verifier,
        auth=auth_settings,
    )

    @mcp.tool(annotations=READ_ONLY)
    def search(query: str) -> dict[str, Any]:
        """Search the insurance documents available to you (statements of values and slips) by insured name, document type or keyword. Returns ids to pass to the other tools."""
        docs = store.search(query, _org())
        return {"results": [{"id": d.id, "title": d.title, "url": _doc_url(d), "type": d.kind} for d in docs]}

    @mcp.tool(annotations=READ_ONLY)
    def fetch(id: str) -> dict[str, Any]:
        """Fetch the full contents of one document by id: the slip text page by page, or the statement of values as extracted rows."""
        doc = _get(id)
        if doc.kind == "slip":
            text = slips.pdf_text(doc.path)
        else:
            result = _load_sov(doc)
            lines = [f"Sheet '{result.sheet}', header row {result.header_row}"]
            for loc in result.locations:
                lines.append(
                    f"Row {loc['source']['row']}: {loc['location_id']} | {loc['address']}, {loc['city']} {loc['postcode'] or ''} | "
                    f"{loc['occupancy']} | {loc['construction']} | built {loc['year_built']} | TIV {loc['tiv']:,}"
                )
            text = "\n".join(lines)
        return {"id": doc.id, "title": doc.title, "text": text, "url": _doc_url(doc), "metadata": {"type": doc.kind, "file": doc.file}}

    @mcp.tool(annotations=READ_ONLY)
    def extract_sov(document_id: str) -> dict[str, Any]:
        """Extract every location from a statement of values with normalised fields (address, postcode, occupancy, construction, year built, building, contents and BI values, TIV). Each value includes its source cell."""
        doc = _require(document_id, "sov")
        return {"document_id": doc.id, "title": doc.title, **_load_sov(doc).as_dict()}

    @mcp.tool(annotations=READ_ONLY)
    def validate_sov(document_id: str) -> dict[str, Any]:
        """Check a statement of values for problems that block pricing: missing or invalid postcodes, TIV that does not add up, impossible build years, missing construction and duplicate locations."""
        doc = _require(document_id, "sov")
        result = _load_sov(doc)
        issues = sov.validate_sov(result)
        return {
            "document_id": doc.id,
            "locations_checked": len(result.locations),
            "issue_count": len(issues),
            "errors": sum(1 for i in issues if i["severity"] == "error"),
            "issues": issues,
        }

    @mcp.tool(annotations=READ_ONLY)
    def portfolio_summary(document_id: str) -> dict[str, Any]:
        """Summarise a statement of values: total insured value, split by occupancy and construction, and the largest locations."""
        doc = _require(document_id, "sov")
        return {"document_id": doc.id, "title": doc.title, **sov.portfolio_summary(_load_sov(doc))}

    @mcp.tool(annotations=READ_ONLY)
    def extract_slip_terms(document_id: str) -> dict[str, Any]:
        """Extract sublimits and deductibles from a property slip, each with amount or percentage, minimum, basis (any one occurrence, aggregate, each and every loss) and the page and line it came from. Lines the parser could not read are listed so nothing is silently dropped."""
        doc = _require(document_id, "slip")
        return {"document_id": doc.id, "title": doc.title, **slips.extract_slip_terms(doc.path)}

    @mcp.custom_route("/documents/{doc_id}", methods=["GET"])
    async def download(request: Request):
        """Original file, so citations in ChatGPT open the real document."""
        org = auth.DEFAULT_ORG
        if auth.auth_enabled():
            header = request.headers.get("authorization", "")
            token = header.removeprefix("Bearer ").strip()
            access = await verifier.verify_token(token) if token else None
            if access is None:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            org = str((access.claims or {}).get(auth.ORG_CLAIM) or auth.DEFAULT_ORG)
        try:
            doc = store.get_document(request.path_params["doc_id"], org)
        except store.DocumentNotFound:
            return JSONResponse({"error": "not found"}, status_code=404)
        return FileResponse(doc.path, filename=doc.file)

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(request: Request):
        return JSONResponse({"status": "ok"})

    return mcp


def transport_security() -> TransportSecuritySettings:
    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "https://chatgpt.com", "https://chat.openai.com"]
    public = public_base_url()
    if not public.startswith("http://localhost"):
        host = public.split("://", 1)[1].split("/", 1)[0]
        hosts.append(host)
        origins.append(public)
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = build_server()
    log.info("Serving on http://%s:%s/mcp (auth: %s)", host, port, "oauth" if auth.auth_enabled() else "none")
    server.run(
        transport="streamable-http",
        host=host,
        port=port,
        stateless_http=True,
        json_response=True,
        transport_security=transport_security(),
    )


if __name__ == "__main__":
    main()

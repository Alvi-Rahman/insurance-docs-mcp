# Design notes

How the server works, the decisions behind it, and what it deliberately leaves out.

## Request path

1. ChatGPT sends a JSON-RPC request (`tools/list` or `tools/call`) over Streamable HTTP to `/mcp`.
2. The transport checks the `Host` and `Origin` headers against an allow-list (DNS rebinding protection). A request for an unknown host gets 421 before any MCP code runs.
3. In OAuth mode, bearer-auth middleware takes the token from the `Authorization` header and calls `JWTVerifier.verify_token`. No valid token means 401, with a `WWW-Authenticate` header pointing to `/.well-known/oauth-protected-resource/mcp`. That pointer is how ChatGPT finds the identity provider and starts sign-in.
4. The MCP SDK puts the verified token in a context variable. Each tool calls `_org()`, which reads the organisation claim from that token.
5. `store.get_document(id, org)` returns the document only if it belongs to that organisation. Otherwise it raises the same "not available to you" error it raises for an id that doesn't exist.
6. The extractor runs and the result goes back as structured content (JSON the model can read field by field) plus a text copy.

The server keeps no session state (`stateless_http=True`). Every request carries everything needed to answer it, so it can scale horizontally or sleep on a free tier without losing anything.

## Decisions

**Resource server, not authorisation server.** The MCP SDK can act as a full OAuth authorisation server, issuing tokens and storing clients. This server doesn't. It only verifies tokens issued by a real identity provider. That leaves password storage, MFA, client registration and token lifetimes to software built for them, and keeps this codebase small enough to review. The cost is a dependency on an external provider, which almost every company already has.

**Checks done locally against the JWKS.** Tokens are verified with the provider's public keys (cached by `PyJWKClient`), not by calling an introspection endpoint on every request. It's faster and still works if the provider has a short outage. The trade-off is that a revoked token stays valid until it expires, which is why access tokens should be short-lived.

**Audience check.** A token issued for some other API must not work here, even when it's signed by the same provider. `aud` must equal this server's `/mcp` URL. Without that, any token from the same tenant could be replayed against this server (the "confused deputy" problem).

**Isolation lives in the server, not the prompt.** The model is never trusted to filter documents. Even a prompt-injected request for `sov-acme` from a `demo` user fails in `store.get_document`. Downloads at `/documents/{id}` repeat the same check, because custom routes sit outside the MCP auth middleware.

**Same error for "missing" and "forbidden".** If the two errors differed, a user could probe which document ids exist in other organisations.

**Expected errors are `ToolError`.** In MCP SDK 2.x an unexpected exception reaches the model as a generic "Error executing tool", and its detail stays in the server log. That's right for crashes, but useless when the user asked for a slip using an SOV id. Those cases raise `ToolError` with a message the model can act on ("this is a statement of values; use the matching tool").

**Read-only annotations.** Every tool declares `readOnlyHint=True` and `destructiveHint=False`. ChatGPT uses these hints to decide when to ask the user for confirmation.

**Rules, not a model, for extraction.** Header synonyms, money parsing and the slip regexes are deterministic. The output is reproducible and testable, and every value can point to its source cell. The model in ChatGPT does the reasoning on top ("is this flood sublimit adequate?"). It doesn't do the extraction. A line the slip parser can't read goes into `unparsed_lines` and is never guessed. Silent omission is the failure that matters most in insurance.

**Computed values are labelled.** When an SOV has no TIV column, TIV is building plus contents plus BI, and its source says `computed: building + contents + BI` in place of a cell reference. The model is told to say so when it reports the figure.

## Evals

There are four metrics, all strict:
- A row counts only if all 12 fields match.
- A slip term counts only if all seven attributes match.
- Validation issues are scored for both precision (no false alarms) and recall (nothing missed).

Partial credit hides the errors underwriters care about, like the right amount with the wrong basis.

The sample set is synthetic and was written alongside the parsers, so 100% shows the harness works and nothing has regressed. It says nothing about accuracy on real submissions. For a real measurement you'd want a held-out set of reviewed documents that the parser author never saw, and you'd watch the share of `unparsed_lines` in production.

## What I'd add next

- An LLM fallback for lines the rules can't parse. Its output would be labelled as model-extracted, scored separately in the evals, and never mixed silently with rule output.
- Uploads, so users can bring their own documents. That needs a write tool, per-organisation storage, malware scanning and size limits.
- Non-UK postcode and address validation, ideally through a geocoder.
- OCR for scanned slips.
- Rate limiting per organisation, and structured audit logs of which user read which document.

## Questions to be ready for

**Why is the eval score 100%?** Because the data is synthetic and was built with the parser. The harness is the point: strict metrics, CI that fails on regression, and ground truth kept apart from the code.

**What happens if the token has no `org_id`?** It falls back to `DEFAULT_ORG`. For real data you'd set that to empty, and the server then refuses the request.

**Why Streamable HTTP and not SSE?** It's the current MCP transport. It works through ordinary HTTP infrastructure and suits stateless servers. ChatGPT supports both.

**How would you scale it?** It's stateless, so you run more replicas behind a load balancer. Extraction for large SOVs would move to a background job with a cache keyed by document hash.

**How does ChatGPT know where to sign in?** From the 401 and the protected-resource metadata, which name the authorisation server. ChatGPT then reads the provider's metadata, registers a client (if the provider allows dynamic registration), and runs the authorisation-code flow with PKCE.

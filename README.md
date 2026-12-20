# insurance-docs-mcp

A read-only MCP server that lets ChatGPT (or any MCP client) read insurance submissions: statements of values (SOVs) and property slips. It extracts locations, sublimits and deductibles, flags data problems that block pricing, and returns the source of every value (spreadsheet cell, or slip page and line) so a reviewer can check the answer instead of trusting it.

All documents in `data/` are synthetic. The companies, addresses and values are invented.

## In ChatGPT

Connected as a custom plugin, asked which Northwind locations need fixing before pricing:

![ChatGPT using the validate_sov tool to list problem locations with cell references](docs/images/chatgpt-validate-sov.png)

The model builds its answer from the tool output, then turns it into a checklist. It labels figures it calculated itself (such as an adjusted TIV) as calculated, as the server's instructions ask:

![Remediation checklist ChatGPT produced from the validation results](docs/images/chatgpt-checklist.png)

## Why it exists

Underwriters receive SOVs in every layout imaginable: title rows above the header, "Bldg Value" in one file and "Buildings" in the next, currency typed as text, total rows mixed in with locations. Slips state limits as "£1.5m AGG" or "GBP 5,000,000 any one occurrence and in the aggregate". A model can read these, but a reviewer still needs to know where each number came from. Every value this server returns has a source attached.

## Tools

| Tool | What it returns |
|---|---|
| `search` | Documents you can access, matched by insured name, type or keyword |
| `fetch` | Full text of a slip (page by page) or the extracted rows of an SOV |
| `extract_sov` | Every location with normalised fields and the cell each value came from |
| `validate_sov` | Missing or invalid postcodes, TIV that doesn't add up, impossible build years, missing construction, duplicate locations |
| `portfolio_summary` | Total insured value, split by occupancy and construction, and the largest locations |
| `extract_slip_terms` | Sublimits and deductibles with amount or percentage, minimum, basis, and page and line. Lines it couldn't parse are listed, so nothing is dropped silently. |

All tools are marked read-only (`readOnlyHint`), so ChatGPT can call them without asking for write confirmation.

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python scripts/generate_sample_data.py   # rebuilds data/ (already committed)
pytest -q                                # 31 tests
python evals/run_evals.py                # scores the extractors against ground truth
insurance-docs-mcp                       # serves http://127.0.0.1:8000/mcp
```

In a second terminal, check it the way ChatGPT will talk to it:

```bash
python scripts/smoke_test.py --url http://127.0.0.1:8000/mcp
```

## Connect it to ChatGPT

ChatGPT needs a public HTTPS address. Two options:

**Quick test with a tunnel**

```bash
cloudflared tunnel --url http://localhost:8000      # or: ngrok http 8000
PUBLIC_BASE_URL=https://<your-tunnel-host> insurance-docs-mcp
```

`PUBLIC_BASE_URL` adds the tunnel's host to the server's allowed hosts. Without it, requests forwarded with a different `Host` header are rejected with 421 (DNS rebinding protection).

**Deploy on Render (free)**: push this repo to GitHub, then in Render choose **New → Blueprint** and pick the repo. `render.yaml` does the rest, and the server picks up its public URL automatically. Your MCP URL is `https://<service>.onrender.com/mcp`. The free plan sleeps when idle, so the first call after a pause is slow.

**Deploy the container anywhere else** (Fly.io, Cloud Run, ECS, anything that runs Docker)

```bash
docker build -t insurance-docs-mcp .
docker run -p 8000:8000 -e PUBLIC_BASE_URL=https://your-host insurance-docs-mcp
```

Then in ChatGPT:

1. Turn on developer mode. At the time of writing it is under **Settings → Apps → Advanced settings**. Availability depends on your plan and, for Business and Enterprise workspaces, on an admin setting. OpenAI's developer mode guide has the current details.
2. Create an app with the URL `https://your-host/mcp`. Choose **No authentication** for the open demo, or **OAuth** if you set `AUTH_MODE=oauth`.
3. In a new chat, enable the app from the developer mode tools menu and try:
   - "Which locations in the Northwind statement of values have problems I should fix before pricing? Give me the cell references."
   - "Summarise Harbour Logistics' sublimits and excesses and tell me which page each one is on."
   - "Does the Northwind slip's flood sublimit look adequate for their largest flood-exposed location?"

## OAuth

With `AUTH_MODE=oauth` the server acts as an OAuth resource server. It never sees passwords. ChatGPT finds your authorisation server through the protected-resource metadata at `/.well-known/oauth-protected-resource/mcp`, the user signs in with your identity provider, and every request then carries a bearer token. Before any tool runs, the server checks the token's signature (against the issuer's JWKS), issuer, audience, expiry and the `docs:read` scope.

The `org_id` claim (configurable with `AUTH_ORG_CLAIM`) decides which documents a user can see. A document from another organisation behaves exactly like one that doesn't exist, in search results, tool calls and file downloads.

Example with Auth0:

1. Create an API whose identifier is `https://your-host/mcp`, and add the permission `docs:read`.
2. Enable dynamic client registration so ChatGPT can register itself, or create an application and enter its client details in ChatGPT if your setup allows that.
3. Add an `org_id` claim to access tokens (for example with a post-login Action).
4. Run with the settings in `.env.example`.

Any OIDC provider that publishes a JWKS works the same way (Okta, Entra ID, Keycloak, Cognito).

## Evals

`evals/run_evals.py` compares the extractors with hand-checked ground truth in `data/ground_truth/`:

| Metric | Definition | Current |
|---|---|---|
| SOV row accuracy | Rows where all 12 fields match | 100% of 19 |
| SOV field accuracy | Individual values that match | 100% |
| Validation issues | Precision and recall of (location, issue) pairs | 100% / 100% |
| Slip term accuracy | Terms where kind, peril, currency, amount, percentage, minimum and basis all match | 100% of 14 |

CI runs the evals on every push and fails the build on any regression.

These numbers come from a small synthetic set written alongside the parsers, so they show the harness works and catches regressions. They are not a claim about accuracy on real submissions. To measure that, add your own documents to `data/documents/`, list them in `data/manifest.json` and add their reviewed values to the ground-truth files.

## Security notes

- Every tool is read-only. Nothing in a conversation can change a document.
- Organisation isolation is enforced on the server for every tool call and download, not left to the model.
- DNS rebinding protection is on. Only localhost and your `PUBLIC_BASE_URL` host are accepted.
- Error messages don't reveal whether a document exists in another organisation.
- Don't load real customer data into the open demo mode.

Design decisions, the request path and the trade-offs are in [docs/DESIGN.md](docs/DESIGN.md).

## Project layout

```
src/insurance_docs_mcp/
  server.py   MCP tools, OAuth wiring, download and health routes
  sov.py      SOV header detection, normalisation, validation, summary
  slips.py    Sublimit and deductible parsing with page and line references
  store.py    Document registry with per-organisation access
  auth.py     JWT verification against your provider's JWKS
scripts/      Sample data generator and HTTP smoke test
evals/        Ground-truth scoring
tests/        Unit and in-process MCP tests
```

## Limitations

- Slips are parsed with rules, not a model, so unusual layouts end up in `unparsed_lines` and are reported, not guessed.
- Postcode validation is UK-only.
- Scanned PDFs need OCR first.

MIT licensed.

# SPARKTACUS Workforce Navigator

Technical specification • v0.2 • December 16, 2026 • Local spaCy implementation

## Product decision

Build a graphical employment counselor that answers questions about training using the public [DC Networks](https://www.dcnetworks.org/) Program Search form. A user can describe a goal, inspect the search terms, compare courses and export a shortlist. DC Networks supplies live records on demand. The first release requires no local catalog database, full crawl, sign-in or stored profile.

The [existing private prototype](https://dc-training-finder-83hc.nurturinggecko6.chatgpt.site) provides the starting point for filtering, comparison and CSV export. Its 83 entries are a separate curated collection. The new build adds a question-first interface, local spaCy parsing and separately selectable sample sources. Live remains gated pending verification.

## Architecture

```mermaid
flowchart TD
  GUI[Question-first browser GUI] -->|Question| Host[FastAPI application backend]
  Host --> NLP[Local spaCy PhraseMatcher and Matcher]
  NLP -->|Validated terms and filters| GUI
  GUI -->|Reviewed search| Engine[Session-scoped Python search engine]
  Engine --> CSV[CSV and JSON fixtures]
  Engine -->|Structured results and coverage| GUI
```

The application uses `spacy.blank('en')` with locally maintained topic, provider, location and preference rules. It does not need a statistical language-model download, API credentials or an MCP server. The user reviews a proposed search, with detailed preferences available in a collapsed Refine search section. Explicit filters bypass parsing. Full DC Networks search remains gated pending verification. Separately, an on-demand source-detail collector can read the existing provider and PDF links without receiving personal narratives.

FastAPI calls a separate Python search engine for each anonymous browser session. Calls are serialized with a per-session lock and run in a thread. Records and single-use cursors expire after 30 minutes of inactivity. No child process or persistent catalog database is required. The original MCP and language-model design is superseded by this architecture.

## User experience

1. **Search.** Display a natural-language input, a Search button and an explicit Live or Sample selector. Offer editable keyword, provider, location, delivery format, maximum duration and funding filters. Show which filters are applied locally. Never transmit a personal narrative to the website.
2. **Inspect.** Display query terms as editable chips. Show source, retrieval time, pages read, raw rows, repeat rows, unique matches, exclusions and unresolved values. Separate confirmed matches from possible matches with missing information. Show “More results available” whenever coverage is partial.
3. **Compare.** Keep up to four selections across pages. Compare provider, credential, location, format, duration, published price, program approval, funding status, next start and evidence. Show why each matches and which facts require confirmation. Allow keyboard navigation, visible focus and screen-reader announcements of result counts.
4. **Act.** Export all fetched rows or the filtered shortlist with provenance. Offer a provider inquiry and a link to [DCWorks funding guidance](https://dcworks.dc.gov/page/information-prospective-trainees). Let the user send any inquiry independently.

A listing alone cannot establish subscription access, tuition coverage, individual eligibility or current availability. Show those as separate facts. For “free only,” unknown prices appear under “Cost to verify” and are excluded from confirmed free results.

## Local parsing and backend interface

`POST /api/plan` accepts `goal` and `mode`. The spaCy parser identifies a topic or provider, supported delivery/location/funding preferences, maximum cost/duration, and exclusions. It returns 1–3 short search terms, filters, suggested collection, explanations and `parser_version`. Topic expansions are shown explicitly. Unknown or ambiguous requests prompt clarification; unsupported details are identified. Numeric negatives and unsupported minimum constraints are rejected. Month limits use 52/12 weeks and disclose that conversion. This is a bounded English rule system, not unrestricted conversational reasoning.

All three starting points in the GUI pass through this same parser. No model credentials or external planning service are used. The user can edit the plan before searching.

| Route | Input | Output |
|---|---|---|
| `POST /api/search` | Mode, 1–3 terms, optional filters and 1–3 page budget | Search ID, records, counts, coverage, warnings, optional cursor |
| `POST /api/next` | Search ID and opaque cursor | Cumulative results/counts and next cursor |
| `POST /api/compare` | Search ID and 1–4 returned IDs | Comparison with evidence and unknowns |
| `POST /api/details` | Search ID and returned record ID | Dated source evidence from bounded public HTML/PDF retrieval |
| `POST /api/export` | Search ID, raw/filtered/selected scope, optional IDs | CSV with provenance |
| `POST /api/reset` | No data | Cleared browser session |

Schemas reject extra properties, unsupported modes, negative limits, invalid comparison IDs and arbitrary URL arguments. Cursors belong to one browser session and are consumed once. CSV generation is owned by the backend. Live calls return an explicit unavailable response until the separate live integration passes.

### Example request

A user asks “Can I get Pluralsight courses online for free?” The backend turns that into the following request to `/api/search`.

```json
{
  "mode": "sample",
  "terms": ["Pluralsight"],
  "filters": {"provider": "Pluralsight", "max_cost_usd": 0},
  "page_budget": 1
}
```

Search the provider field in the raw sample. Report 10 raw hits with cost unknown. The address says Online while the format field says Not applicable. Display both facts. The counselor should explain that the sample cannot establish access and suggest checking for a sponsored license. Never present ten listings as ten free courses.

### Example record

The following sample comes from page 5, row 78. Its ID is a fixture locator.

```json
{
  "id": "sample-A-005-078",
  "title": "A Leader's Guide to Overcoming Unconscious Bias (Beginner)",
  "provider": "Pluralsight",
  "provider_raw": "Pluralsight\nOnline",
  "leads_to": "Course",
  "address": "Online",
  "format_raw": "Not applicable",
  "format": null,
  "duration_raw": "N/A",
  "weeks": null,
  "price_usd": null,
  "wioa_approval": "unknown",
  "funding": "unknown",
  "source": {"mode": "sample", "category": "A", "page": 5, "row": 78}
}
```

For live records include retrieval time in UTC, search term, source host and a stable public link when available. Use a session-scoped ID if the source has no durable identifier. Keep original fields alongside normalized values. Never expose session-bound links. For curated JSON, preserve the source label, URL and textual cost, duration and entry requirements. Do not infer exact prices from phrases such as “usually free.”

## Source adapters

### Live DC Networks

Previous public navigation verified Education and Training → Program Listing and pagination. Program Search is a separate flow. Its keyword controls, matching semantics, provider filters and result schema require an integration test before enabling Live mode. Earlier direct links returned session timeouts and an automated login was denied.

1. Enter through the homepage and follow Education and Training → Program Search. Use a fresh anonymous session. Inspect available controls and submit the narrowest supported search. If a provider filter is unavailable, flag limited provider coverage. Never claim a title-only search exhausts a provider catalog.
2. Wait for results or an explicit empty state. Map fields by header label. Parse optional program cost and approval only when shown explicitly. Preserve the Hours/Weeks pair verbatim until the meaning of hours is verified.
3. Use the available page-size selector up to 100 rows. Verify the selected page and new result content after navigation. Stop on a repeated page, exhausted budget or final page. Keep an opaque cursor bound to the session, query and expiry. Process terms round-robin and retain unfinished terms.
4. Allow one active source request per search and one browser worker in the pilot. Use a 45-second per-navigation timeout and a 120-second call budget. Retry a transient timeout once within budget. On denial, CAPTCHA or sign-in requirement, stop. Respect source limits and review permitted use before hosted deployment.
5. On failure return collected rows with a typed warning such as `ACCESS_DENIED`, `SESSION_EXPIRED`, `SCHEMA_CHANGED` or `TIMEOUT`. Offer a user-selected sample search. A failed search must never appear as zero matches.

### Offline sample data

The accompanying ZIP contains these files under `samples/`. Run this mode without a browser or network. Use explicit filters or a deterministic example query when no model is configured.

| File | Rows | Role |
|---|---:|---|
| DCNetworks_A_001-010.csv | 1,000 | Primary fixture from ten 100-row public listing pages |
| DCNetworks_A_unique.csv | 963 | Expected first occurrence of each six-field tuple |
| DCNetworks_A_Pluralsight.csv | 10 | Expected provider subset of the raw fixture |
| catalog.json | 83 | Separate prototype collection with 38 provider listings and 45 historical records |

Read CSV with UTF-8 BOM support and quoted multiline fields. The first six columns are program name, outcome, provider, address, length and format. Preserve columns seven through nine as page, row and repeat flag. Recompute duplicates independently. The unique and Pluralsight files are test expectations and must never be appended to the raw source. Keep the curated collection separately selectable. The A sample is alphabetically biased and unsuitable for estimating market share or total enrollment.

## On-demand provider details

A card with a source URL offers Get source details. The backend reads at most two public HTML/PDF documents, following an exact-title course link or a relevant UDC pathway flyer. Evidence is labeled by scope (course, regional class, provider, pathway or document page), URL and retrieval time. Class schedules for other campuses are excluded from the regional schedule. PDFs are bounded text excerpts, not inferred table fields. Only trusted public HTTPS source hosts are supported; arbitrary URLs are not accepted. Requests are serialized, downloads capped at 8 MB, and calls bounded to 40 seconds. Results remain available on source failure.

Collected evidence is session-cached and included in comparison and CSV exports. It is shown alongside the fixture and does not silently overwrite source fields or promote a possible match. The interface labels these groups Matches your search and Missing details, explaining that neither establishes admission, funding or individual eligibility. Default sample search and question parsing remain offline; explicitly requesting source details uses the network.

## Matching, privacy and operations

- Group exact six-field repeats while retaining all original occurrences. In live mode preserve separate offerings when source IDs, costs, dates or approval evidence differ. Flag similar names for review. Preserve distinct remote and classroom offerings.
- Normalize case and whitespace for search only. Match any term against title, provider and outcome. Combine filters with AND. Rank exact provider or title matches first, followed by phrase and token matches. Break ties by title, provider and ID. Explain the matching field. Keep raw results available.
- Keep records, selections and cursors in memory for 30 minutes of inactivity. Clear them on reset. Log only counts, latency, error codes and source mode. Avoid raw prompts, page HTML, identifiers and personal history in logs. Render source text as plain text and neutralize spreadsheet formulas on CSV export.
- Track search completion, time to first result, partial responses, duplicate rate, unknown costs and failed source requests. Compare the pilot with manual search using the same tasks, measuring time and correct answers. Do not claim savings before testing.

## Delivery and acceptance

| Stage | Pass condition |
|---|---|
| 1. Fixture adapter and GUI | Reproduce 1,000 raw rows, 963 distinct tuples and 37 repeats. Match the ten provider rows exactly. Preserve multiline fields after CSV round trip. |
| 2. Local spaCy integration | A parsed question and equivalent manual filters produce the same results. Reject a fifth comparison, invalid cursor, cross-session ID and arbitrary URL. |
| 3. Live pilot | In a public browser session, test a keyword, a provider and a zero-result query against manual searches. Verify a second page, optional fields, timeout handling and cancellation. Document unsupported filters. |
| 4. Demonstration | Show comparable courses, unknown funding, source attribution and export. Confirm sample data remains usable during a simulated source outage. |

Keep live mode disabled until stage 3 passes. Bulk ingestion, automated enrollment, signed-in scraping and individual funding decisions are outside v0.1. A future authorized API or bulk feed can implement the same adapter contract without changing the GUI or prompt.

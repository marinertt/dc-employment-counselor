# SPARKTACUS Workforce Navigator

A local training counselor with a question-first browser interface, **spaCy question parsing**, and direct Python search. No MCP server, API key, downloaded language model, login, database, browser driver or network connection is required for Sample mode.

## Run

```sh
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
venv/bin/python -m uvicorn navigator.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open **http://127.0.0.1:8000**. Choose a starting point or describe a training goal. Review the proposed search, then choose **Show me the programs**. Detailed preferences remain under **Refine search**.

Try:

- “I want to get into IT, but I’m not sure where to start.”
- “I’m interested in healthcare.”
- “Nursing online under $500 within 12 weeks, but not medical billing.”
- “Can I get Pluralsight courses online for free?”
- “I want to learn welding.”

The Pluralsight example produces ten programs with missing details and zero confirmed free courses. The address says Online; the original format says Not applicable; price is unknown. Those remain separate facts.

## How question parsing works

`navigator/planner.py` creates one cached `spacy.blank('en')` pipeline. spaCy's `PhraseMatcher` identifies topic aliases, providers from the fixtures, locations, format, free-cost requests and funding preferences. Its token `Matcher` recognizes explicit IT references, numeric prices and durations. Local scope rules preserve exclusions and distinguish “not sure” from “not nursing.” No statistical model or language-model service is used.

The parser returns 1–3 terms, supported filters, suggested sample collection, explanations and its version. Topic expansions are explicit: IT → technology/computer/cyber; healthcare → health/medical/nursing. Unrecognized short topics use content words rather than the whole narrative. Ambiguous requests ask for clarification. Details that cannot be applied are identified in the explanation. Negative numbers and unsupported minimum price/duration constraints are rejected. Month limits are converted using 52/12 weeks and disclosed. This is a bounded, rule-based English parser; it does not provide unrestricted conversational reasoning. Vocabulary and patterns are maintained in `TOPICS`, `FORMATS`, `LOCATIONS` and `LocalPlanner`.

The browser sends every question, including starter buttons, to `/api/plan`. It has no independent keyword parser. Users can edit all proposed terms and filters before searching. Unknown prices, formats, duration or funding remain programs with missing details; nothing in parsing establishes access or eligibility.

## Architecture

```mermaid
flowchart TD
  GUI[Question-first browser UI] --> API[FastAPI backend]
  API --> NLP[Local spaCy parser]
  NLP --> Plan[Validated terms and filters]
  Plan --> GUI
  GUI -->|Reviewed search| Engine[Session-scoped Python search engine]
  Engine --> Fixtures[Listing CSV or separate curated JSON]
  Engine --> GUI
```

Each anonymous browser session has its own `Engine`, records and cursors. Search calls run directly in a thread behind a per-session lock. No subprocesses are launched. State expires after 30 minutes of inactivity; reset discards the session. The UI also clears displayed results and selections after inactivity. A new search clears selections. The local pilot allows 12 browser sessions and at most 10 recent searches per engine.

HTTP routes (`/docs` has schemas):

| Route | Purpose |
|---|---|
| `GET /api/config` | Parser capability and Live gate |
| `POST /api/plan` | Local question → editable terms, filters, explanations |
| `POST /api/search` | Typed search and coverage |
| `POST /api/next` | Single-use, session-bound pagination cursor |
| `POST /api/compare` | Compare 1–4 distinct returned IDs |
| `POST /api/details` | Retrieve bounded public HTML/PDF evidence for a returned course |
| `POST /api/export` | Export raw, filtered or selected records with provenance |
| `POST /api/reset` | Discard session state |

This replaces the original MCP/model architecture in [the technical specification](workforce-navigator.md). Old `OPENAI_API_KEY` and `OPENAI_MODEL` settings are unused. The MCP host, server and dependency have been removed.

## Samples, comparison and export

To explore the 1,000-row CSV, open **Refine search**, select **DC Networks · A listing**, enter **A**, clear filters, and fetch the remaining pages. Final counts: **1,000 raw / 963 unique / 37 repeats**. The budget of 1–3 batches per call is shared across terms, processed round-robin, with up to 100 rows per batch. Sample batching does not imply live website pagination.

The unique and Pluralsight CSVs are test expectations, never additional search sources. The separate curated collection retains 83 records, source labels and URLs, original prices, durations and entry requirements. The A listing is alphabetically biased and incomplete.

Select up to four courses across display pages or additional fetches. Compare evidence, copy a provider inquiry, or export selected, filtered or all fetched rows. Filtered export includes confirmed and possible matches. Raw export retains repeat occurrences. Provenance, original fields, applied filters and coverage are included, multiline text is preserved, and potential spreadsheet formulas are neutralized.

## Source details and match labels

A **Matches your search** label means the available facts meet the criteria you supplied. It does not imply that every field is known, the provider is approved, a place is available, or you are eligible. A **Missing details** label means a fact needed to check an active preference is unknown. For example, a topic-only IT search can match despite an unknown price; the same listing cannot be a confirmed match for free-only training when its price is unknown. Each card identifies the missing preference facts.

Choose **Get source details** on a card with a source URL to retrieve more information. This action requires internet access; ordinary sample search and local parsing remain offline. The collector supports the existing Per Scholas and UDC webpages and linked PDFs, plus the historical DCWorks PDF. It reads at most two documents: the original source and an exact-title course detail link or the program's relevant UDC pathway flyer. Requests are serialized, limited to trusted public HTTPS hosts, capped at 8 MB per document, and bounded by a 40-second request timeout. Redirect destinations are checked before retrieval. The endpoint accepts only returned record/search IDs, never a user-supplied URL.

Descriptions, credentials, requirements, duration, regional schedule, and application/admissions resources appear as labeled source evidence with document URLs and retrieval timestamps. A regional class schedule is selected separately from other campuses. Evidence scopes distinguish course, location, provider, pathway and PDF-page context. PDF text may have imperfect column order; excerpts never silently become normalized course prices, funding or eligibility facts. Newly collected information is shown alongside the original snapshot, not silently substituted into its filter fields or match status.

Details are cached for that record in the browser session and included in comparison and CSV export. They clear with the session. Errors leave sample search usable; no CAPTCHA or login is attempted. Missing source links in the CSV remain missing. No full crawl, enrollment, form submission or automatic update of the fixture files occurs.

## Live mode

**Disabled pending integration verification.** A live request returns `LIVE_NOT_VERIFIED`, unavailable coverage and null counts. It does not claim zero results or switch silently to samples. spaCy changes question parsing, not access to the live site.

The future adapter must enter the public homepage, navigate **Education and Training → Program Search**, and verify keyword/provider/empty-result searches against manual results, a second page, optional fields, timeouts, denial handling and cancellation. No login is planned. The old `dc_programs.py` listing scraper is separate from this app. No hosted deployment is included.

## Latest DC Networks connection check

An anonymous Selenium check connected to the homepage and followed its actual Individuals → Education and Training link. The destination returned a Cloudflare “Sorry, you have been blocked” page before the search form or any course results. The attempt stopped at that denial; no login or challenge bypass was attempted. Live Program Search remains unverified and disabled. Public provider-page/PDF detail collection is a separate, successfully tested connection.

## Verification

```sh
venv/bin/python -m pytest -q tests
node --check navigator/static/app.js
```

Tests also verify scoped HTML/PDF extraction, source restrictions, session-bound detail requests, caching, failure recovery and evidence exports. Tests verify local topic/provider parsing, free/online constraints, budgets and durations, location and exclusions, ambiguity and negative constraints, planning/manual-search parity, no network or subprocess calls during parsing, exact fixture matches, duplicate counts, multiline exports, cursor replay rejection, comparison limits, cross-session isolation, expiry/reset, explicit live failure and sample recovery.

The app logs operation names, modes, counts and latency only. Prompts, personal narratives, HTML and record IDs are not logged. Bind to localhost and disable access logs as shown. Source text is rendered as text, and cross-origin mutations are rejected. Browser visual verification was unavailable in the current environment.

Reference: [spaCy rule-based matching](https://spacy.io/usage/rule-based-matching/).

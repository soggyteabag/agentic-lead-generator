# Agentic AI Lead Generator

A stateful LLM pipeline that finds, scores, and logs B2B leads. Claude orchestrates all pipeline logic — there is no scraping code, no scoring functions, no CSS selectors. The entire agent lives in `prompts/system.md`.

## How it works

This runs inside **Claude Code**. Claude Code already has web search, file read/write, and bash — so it IS the runtime. Python is not needed.

```
prompts/system.md       ← The entire agent — all pipeline logic lives here
prompts/outreach.md     ← Optional: cold-email outreach pipeline (Gmail MCP)
prompts/salesforce.md   ← Optional: Salesforce sync pipeline
data/scraped_log.csv    ← Append-only deduplication state (survives across runs)
output/                 ← Timestamped run CSVs written by the agent
integrations/           ← Output nodes (e.g. Salesforce) that consume those CSVs
examples/sample_leads.csv ← Fake demo data so integrations run with zero setup
```

End-to-end flow: **discover → score → CSV (`output/`) → Salesforce**.

## Running a pipeline

Open Claude Code in this project folder and paste this prompt (edit the niche and location):

```
Read prompts/system.md — that is your full instruction set.

Then run the pipeline with these parameters:
- Niche: plumber
- Location: Manchester
- Min leads: 10
- Max leads: 30
- Min score: 40

Read data/scraped_log.csv first for deduplication state, then begin.
```

That's it. Claude Code handles the web searches, reads and writes the CSVs, deduplicates, scores, and appends to the log.

## First run setup

No installation needed. Just:

1. Make sure `data/scraped_log.csv` exists (it's already in this repo with headers)
2. (Optional) Pre-seed the blacklist — see below
3. Paste the run prompt above into Claude Code

## Pre-seeding the blacklist

Open `data/scraped_log.csv` and add rows for any companies you never want contacted:

```csv
date_added,email,company_normalised,status
2026-05-07,,competitor agency,BLACKLISTED
2026-05-07,,rival firm,BLACKLISTED
```

The `company_normalised` column must use the normalised form: lowercase, no legal suffixes (`ltd`, `limited`, `llc`, `inc`, `group`, `uk`, `co`), no punctuation.

## Output

Each run produces a timestamped CSV in `output/`:
```
output/leads_{location}_{niche}_{YYYY-MM-DD}.csv
```

Columns:
```
timestamp, name, company, role, email, phone, website,
source_url, source_platform, niche_fit_score, size_score,
tech_gap_score, contactability_score, total_score, tier,
notes, status
```

Leads are sorted by `total_score` descending. Hot leads (>= 70) appear first.

## Deduplication

`data/scraped_log.csv` is an append-only log. On every run the agent reads it, builds deduplication sets (seen emails + normalised company names), and skips any lead already in those sets. After each run, all hot and warm leads are appended automatically.

## Updating lead statuses

Open `data/scraped_log.csv` in Excel or any text editor and change the `status` column:

| Status | Meaning |
|---|---|
| `NEW` | Found, not yet contacted |
| `CONTACTED` | Outreach sent |
| `REPLIED` | Responded |
| `CONVERTED` | Became a client |
| `DISCARD` | Not worth pursuing |
| `BLACKLISTED` | Never contact — skipped on all future runs |

## Changing agent behaviour

Edit `prompts/system.md`. No code changes needed. You can adjust:
- Search query templates (Step 2)
- ICP scoring weights and tier thresholds (Step 5)
- Output file format (Step 6)
- Anti-hallucination rules
- Any other pipeline logic

## ICP Scoring

4-dimension rubric, 100 points total:

| Dimension | Max | Key signals |
|---|---|---|
| Niche fit | 35 | Exact match = 35, adjacent = 15–25, stretch = 0–15 |
| Size signal | 25 | Solo/owner-operated = 25, small team = 15, unclear = 5 |
| Tech gap | 25 | No website = 25, basic site = 15, modern site = 5 |
| Contactability | 15 | Direct email = 15, phone only = 8, form only = 3 |

Tiers: **hot** >= 70 | **warm** >= 40 | **discard** < 40

---

## Salesforce integration

The pipeline can push high-scoring leads straight into Salesforce as a full
**Account → Contact → Opportunity → follow-up Task** chain — turning the scraper into an
end-to-end sales pipeline.

The integration ships **dormant**: with no credentials it runs a dry-run or exports import-ready
CSVs, so you can see it work immediately and wire in your own org later.

### Three modes

```bash
# Dry-run (default with no credentials) — prints what it would create, no network calls:
python -m integrations.salesforce

# Live sync (once credentials are set) — creates the records in your org:
python -m integrations.salesforce

# Salesforce Data Loader CSVs (no API access needed):
python -m integrations.salesforce --export-csv

# Target a specific run, or change the score cutoff:
python -m integrations.salesforce --input output/leads_<run>.csv --threshold 80
```

By default it syncs the most recent `output/leads_*.csv` (falling back to
`examples/sample_leads.csv`), keeping only leads with `total_score >= SF_SYNC_THRESHOLD` (70,
configurable in `config.py`).

### Field mapping

| Salesforce object | Field | Source (output CSV column) |
|---|---|---|
| Account | `Name` / `Website` | `company` / `website` |
| Contact | `FirstName` / `LastName` | `name` (split; falls back to company) |
| Contact | `Title` | `role` |
| Contact | `Email` / `Phone` | `email` / `phone` |
| Contact / Opportunity | `LeadSource` | `source_platform` (web→Web, else→Other) |
| Opportunity | `Name` | `"{company} - New Opportunity"` |
| Opportunity | `StageName` / `CloseDate` | `config.py` defaults |
| Opportunity | `Lead_Score__c` | `total_score` (custom field) |
| Task | `Subject` / `ActivityDate` | follow-up, due in `SF_TASK_DUE_DAYS` days |

### Setup for a live sync

1. **Create the Lead Score field.** In Salesforce: Setup → Object Manager → Opportunity →
   Fields & Relationships → New → Number. Use the API name `Lead_Score__c` (or change
   `SF_LEAD_SCORE_FIELD` in `config.py`).
2. **Get your security token.** Salesforce → Settings → Reset My Security Token (emailed to you).
3. **Add credentials.** `cp .env.example .env`, then fill `SF_USERNAME`, `SF_PASSWORD`,
   `SF_SECURITY_TOKEN`, and `SF_DOMAIN` (`login` for production, `test` for a sandbox).
4. **Install the client.** `pip install simple-salesforce`.

Tune stage, close-date window, task subject/timing, and the `LeadSource` mapping in `config.py`.
Already connected a Salesforce MCP to Claude Code? See `prompts/salesforce.md` for the
MCP-driven path.

---

## Optional: Python API wrapper

`main.py`, `config.py`, `requirements.txt`, and `.env.example` are included but not needed for the Claude Code approach. When you're ready to automate runs via the Anthropic API (e.g. scheduled jobs, CLI with `python main.py`):

1. `pip install -r requirements.txt`
2. `cp .env.example .env` — add your Anthropic API key
3. `python main.py`

The Python wrapper uses the same `prompts/system.md` and `data/scraped_log.csv` — no changes needed to the agent itself.

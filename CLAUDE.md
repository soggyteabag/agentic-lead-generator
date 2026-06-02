# Lead Generator — Claude Instructions

## How to run the scraper

**Do NOT run `python main.py` or ask for an `ANTHROPIC_API_KEY`.** This project runs on the user's Claude Code subscription. Claude IS the pipeline agent. (The Python wrapper in `main.py` is an optional path for users who want to automate runs via the Anthropic API — see the README.)

When the user asks to "run the scraper" or "get some leads":

1. Ask for the **niche** and **location** if not provided (defaults: min_leads=5, max_leads=20, min_score=40)
2. Read `prompts/system.md` — this is the full 7-step pipeline to follow
3. Read `data/scraped_log.csv` — load dedup state (seen_emails, seen_companies)
4. Execute all 7 pipeline steps directly using Claude Code tools:
   - **WebSearch** for discovery (all 6 query templates in the system prompt)
   - **WebFetch** to verify contact details from actual pages — never trust search snippets alone
   - **Write** to create the output CSV in `output/`
   - **Bash `cat >>`** to append new leads to `data/scraped_log.csv` without overwriting

## How to run outreach

When the user asks to "send emails", "run outreach", or "draft emails":

1. Check `prompts/email_template.md` exists and contains real copy — if not, ask the user to fill it in first
2. Read `prompts/outreach.md` — this is the full 7-step outreach pipeline to follow
3. Execute all 7 steps directly using Claude Code tools:
   - **Read** `prompts/email_template.md` for the template
   - **Read** all `output/*.csv` files for lead data
   - **Read** `data/scraped_log.csv` for dedup/status state
   - **Gmail MCP** (`mcp__claude_ai_Gmail__authenticate`, `mcp__claude_ai_Gmail__complete_authentication`) to auth, create drafts, and send
   - **Bash `cat >>`** to append `CONTACTED` rows to `data/scraped_log.csv` without overwriting

## How to sync to Salesforce

When the user asks to "sync to Salesforce", "push leads to Salesforce", or "create opportunities":

1. Read `prompts/salesforce.md` — this is the full sync pipeline to follow
2. The sync is handled by a credential-gated Python module. It is **safe to run without any
   credentials** — it falls back to a dry-run that prints what it would create.
3. Execute via Bash:
   - **Dry-run / live:** `python -m integrations.salesforce` (syncs the most recent `output/leads_*.csv`; live only if the user has set Salesforce env vars, otherwise dry-run)
   - **CSV export (no API):** `python -m integrations.salesforce --export-csv`
   - Pass `--input output/<file>.csv` to target a specific run, or `--threshold N` to override the score cutoff
4. Only leads with `total_score >= SF_SYNC_THRESHOLD` (see `config.py`) are synced. Each becomes an
   Account → Contact → Opportunity → follow-up Task.
5. Report the printed summary back to the user. Do not invent credentials or claim records were
   created in Salesforce unless the module reports a live (non-dry-run) sync.

---

## Project context

This pipeline generates B2B leads for any niche + location the user supplies. Ideal targets are
typically small businesses where the owner makes their own purchasing decisions — solo founders,
independent shops, creative studios, agencies. Adjust the niche and location per run.

Previous runs are tracked in `data/scraped_log.csv`. Always check it at the start of every run for deduplication.

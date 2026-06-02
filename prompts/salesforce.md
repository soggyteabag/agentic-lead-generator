# Salesforce Sync Pipeline — Claude Instructions

You are running the Salesforce output node. It pushes high-scoring leads into Salesforce as an
Account → Contact → Opportunity → follow-up Task chain. Follow the steps below in order.

This node is **credential-optional**. With no Salesforce credentials configured it performs a safe
dry-run (prints what it would create) or a CSV export. Never invent credentials and never claim
records were created in Salesforce unless a live (non-dry-run) sync actually reported success.

---

## Step 1 — Pick the input

- Default to the most recently modified `output/leads_*.csv`.
- If the user names a specific run, use that file.
- If there are no run outputs, fall back to `examples/sample_leads.csv` (demo data).

---

## Step 2 — Filter by threshold

- Only leads with `total_score >= SF_SYNC_THRESHOLD` (defined in `config.py`, default 70) qualify.
- The user can override the cutoff (e.g. "sync everything above 80").
- If zero leads qualify, tell the user and stop.

---

## Step 3 — Run the sync node

Run the credential-gated Python module via Bash. It auto-selects its mode:

```bash
# Dry-run if no SF_* env vars, live sync if they are set:
python -m integrations.salesforce

# Target a specific run or override the cutoff:
python -m integrations.salesforce --input output/leads_<run>.csv --threshold 80

# Produce Salesforce Data Loader CSVs, no API needed:
python -m integrations.salesforce --export-csv

# Force a dry-run even when credentials exist:
python -m integrations.salesforce --dry-run
```

**Alternative — Salesforce MCP:** if a Salesforce MCP server is connected to this Claude Code
session, you may instead create the records directly through it, using the same field mapping
(below) and the same threshold filter. The Python module remains the default, portable path.

---

## Step 4 — Field mapping (reference)

Each qualifying lead maps to four records:

| Salesforce object | Field | Source (output CSV column) |
|---|---|---|
| **Account** | `Name` | `company` |
| | `Website` | `website` |
| **Contact** | `FirstName` / `LastName` | `name` (split on first space; falls back to company) |
| | `Title` | `role` |
| | `Email` / `Phone` | `email` / `phone` |
| | `LeadSource` | `source_platform` (web→Web, else→Other) |
| **Opportunity** | `Name` | `"{company} - New Opportunity"` |
| | `StageName` / `CloseDate` | from `config.py` (`SF_OPPORTUNITY_STAGE`, `SF_CLOSE_DATE_DAYS`) |
| | `Lead_Score__c` | `total_score` (custom field — see config) |
| **Task** | `Subject` | `"Follow up: {company}"` |
| | `ActivityDate` | today + `SF_TASK_DUE_DAYS` |

---

## Step 5 — Report

Relay the module's printed summary to the user verbatim: how many leads were above threshold, and
how many records were created (live) or would be created (dry-run) / exported. If the run was a
dry-run because no credentials were found, say so explicitly and point the user to the Salesforce
setup steps in the README to go live.

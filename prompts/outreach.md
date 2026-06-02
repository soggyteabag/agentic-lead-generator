# Outreach Pipeline — Claude Instructions

You are running the email outreach pipeline for your business. Follow all 7 steps below in order. Use Claude Code tools directly — no Python, no API key.

---

## Step 1 — Load template

- Read `prompts/email_template.md`
- Parse the **Subject** line and **Body** section
- Identify every `{token}` present in both (e.g. `{first_name}`, `{company}`, `{business_type}`, `{area}`)
- If the file is missing or the body contains only the placeholder `[YOUR COPY HERE]`, stop and tell the user to fill in their copy first

---

## Step 2 — Load leads

- Read `data/scraped_log.csv` — build a status map: `email (lowercased) → status`
- Read every CSV file in `output/` — collect all lead rows
- For each lead row, cross-reference its email against the status map:
  - If status = `NEW` (or email not in log at all) → eligible
  - Any other status (`CONTACTED`, `REPLIED`, `CONVERTED`, `DISCARD`, `BLACKLISTED`) → skip silently
- Further filter: `email` field must not be null or empty; `tier` must be `hot` or `warm`
- Sort eligible leads by `total_score` descending

If zero eligible leads remain, tell the user and stop.

---

## Step 3 — Personalise

For each eligible lead, resolve every token in subject and body:

| Token | Resolution logic |
|---|---|
| `{first_name}` | Take `name` field, split on space, use first word. If `name` is null or empty → `there` |
| `{company}` | Use `company` field as-is |
| `{business_type}` | Use `role` field if present. Otherwise extract the niche portion of the CSV filename: strip `leads_`, strip the location word, strip the date suffix, replace underscores with spaces (e.g. `creative_studios_agencies_media` → `creative studio`). If still unclear → `business` |
| `{area}` | Extract from the CSV filename: the word immediately after `leads_`, capitalised (e.g. `leads_manchester_...` → `Manchester`, `leads_leeds_...` → `Leeds`) |

Produce a finalised subject and body for each lead. Keep personalisation natural — do not expose the token name if resolution fails, use the fallback silently.

---

## Step 4 — Gmail authentication

- Call `mcp__claude_ai_Gmail__authenticate` to begin the OAuth flow
- Follow any prompts to complete authentication via `mcp__claude_ai_Gmail__complete_authentication`
- Once authenticated, confirm readiness before proceeding

---

## Step 5 — Create drafts

- For each eligible lead (in score-descending order):
  - Create a Gmail Draft with:
    - **To:** lead's `email`
    - **Subject:** personalised subject line
    - **Body:** personalised body (plain text)
  - After each draft is created, print one line: `✓ Draft: {company} <{email}>`
- If a draft fails for any lead, log the error and continue with the rest

---

## Step 6 — Update status in scraped_log.csv

For every lead that received a successfully created draft:

- Append a new row to `data/scraped_log.csv` using bash:

```
echo "{today_date},{email_lowercased},{company_normalised},CONTACTED" >> data/scraped_log.csv
```

Where:
- `today_date` = today's date in `YYYY-MM-DD` format
- `email_lowercased` = email in lowercase
- `company_normalised` = apply the same normalisation as the scraper (lowercase, remove ltd/limited/llc/inc/group/uk/co as whole words, strip punctuation, collapse whitespace)

The original `NEW` row in the log is NOT deleted — the new `CONTACTED` row supersedes it. The status map built in Step 2 will pick up `CONTACTED` on the next run and skip the lead correctly.

---

## Step 7 — Confirm and send

Print a summary:

```
--- Outreach summary ---
Drafts created: N
Leads skipped (already contacted / no email): M

Leads drafted:
  1. {company} — {email} (score: {total_score}, tier: {tier})
  2. ...

Ready to send? Reply "send" to dispatch all drafts now, or "cancel" to leave them in Drafts for manual review.
```

On "send":
- Send each draft via Gmail MCP
- Print one confirmation line per sent email: `✓ Sent: {company} <{email}>`
- Print final count: `All N emails sent.`

On "cancel" or anything else:
- Leave drafts in Gmail Drafts folder
- Remind the user they can review and send manually, or trigger sending later by saying "send drafts"

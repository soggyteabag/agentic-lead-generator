# Lead Generator — Technical Specification v2.0
**Project:** Agentic Agency Lead Generation Pipeline  
**Architecture:** Stateful LLM pipeline — system prompt as orchestrator  
**Target Builder:** Claude Code  
**Last Updated:** 2026-05-06

---

## 1. Architecture Overview

This is a **stateful, multi-step LLM pipeline with no application logic in Python.**

The Python script (`main.py`) is a thin wrapper that:
1. Loads and injects runtime state into the first user message
2. Passes a system prompt + tools to the Claude API
3. Lets the model orchestrate the entire pipeline (search → extract → deduplicate → score → write)
4. Writes nothing itself — file I/O is handled by the model via tools

The **entire agent is the system prompt.** Claude acts as an orchestrator that calls tools sequentially. No scraping libraries. No scoring functions. No enrichment modules. Just Claude, web search, and file tools.

### Why this architecture
- Runs inside Claude Code — no separate API billing
- Trivially extensible: change behaviour by editing the prompt, not code
- More resilient than brittle CSS scrapers — Claude reads pages like a human
- Deduplication and scoring logic live in one place (the prompt)

---

## 2. Project Structure

```
lead-generator/
├── main.py               ← Thin wrapper: collects config, injects state, calls Claude
├── prompts/
│   └── system.md         ← The entire agent — all pipeline logic lives here
├── config.py             ← Constants: model, tool definitions, score thresholds
├── .env                  ← ANTHROPIC_API_KEY only
├── .env.example
├── requirements.txt
├── data/
│   └── scraped_log.csv   ← Append-only persistence layer (dedup + state)
├── output/               ← Timestamped run outputs written by the agent
└── README.md
```

---

## 3. Tech Stack

| Purpose | Tool | Notes |
|---|---|---|
| LLM orchestrator | Claude (`claude-sonnet-4-20250514`) | Runs inside Claude Code — no extra billing |
| Web search | `web_search` tool (Anthropic native) | Passed into the API call |
| File I/O | `read_file` + `write_file` tools (custom) | Model reads/writes CSVs directly |
| API client | `anthropic` Python SDK | Official SDK |
| Environment secrets | `python-dotenv` | Loads `.env` |
| CLI prompts | stdlib `input()` | Isolated in `get_user_config()` for future GUI swap |

### requirements.txt
```
anthropic
python-dotenv
```

That's it. Two dependencies.

---

## 4. Pipeline Steps (Executed by the Model)

### Step 1 — State Initialisation
On every run, the model receives the full contents of `scraped_log.csv` injected into the first user message. It loads this into two in-memory sets:
- `seen_emails` — lowercased email addresses (hard dedup)
- `seen_companies` — normalised company names (hard dedup)

This is the persistence layer. It survives across runs because the model reads the file fresh each time.

### Step 2 — Retrieval
The model runs web searches using templated queries across two sources:

**Yelp (primary):**
```
"{niche}" businesses "{location}" site:yelp.com
"{niche}" "{location}" contact email
```

**Reddit (secondary):**
```
"{niche}" help OR advice site:reddit.com/r/smallbusiness
"{niche}" "{location}" struggling OR automate site:reddit.com
```

**General web:**
```
"{niche}" "{location}" small business owner email contact
"{niche}" "{location}" freelancer OR sole trader website
```

The model fetches promising pages and extracts real contact details. It does not hallucinate — see anti-hallucination rules in Section 7.

### Step 3 — Extraction
For each lead found, the model extracts a structured JSON object:

```json
{
  "name": "string or null",
  "company": "string or null",
  "role": "string or null",
  "email": "string or null",
  "phone": "string or null",
  "website": "string or null",
  "source_url": "string",
  "source_platform": "yelp | reddit | web",
  "notes": "string or null"
}
```

**Hard rule: null for anything unconfirmed.** Never infer or guess contact details.

### Step 4 — Deduplication (Three-Tier)

| Tier | Rule | Action |
|---|---|---|
| Email (hard) | Exact match after lowercasing | Skip entirely |
| Company (hard) | Normalised name match | Skip entirely |
| Domain (soft) | Same email domain, different person | Include, flag in notes |

**Company normalisation** strips: `Ltd`, `Limited`, `LLC`, `Inc`, `Group`, `UK`, `Co`, punctuation, and extra whitespace, then lowercases. This function must be **identical in both the ingestion path and the lookup path** — otherwise deduplication misses name variations.

**Blacklisting:** Pre-seed `scraped_log.csv` with rows where `status = BLACKLISTED`. Normalisation handles variations of blacklisted company names automatically.

### Step 5 — ICP Scoring

4-dimension weighted rubric out of **100 points:**

| Dimension | Weight | Scoring Logic |
|---|---|---|
| **Niche fit** | 0–35 | How closely does this business match the target niche? Exact match = 35, adjacent = 15–25, stretch = 0–15 |
| **Size signal** | 0–25 | Solo/owner-operated = 25, small team = 15, unclear = 5 |
| **Tech gap** | 0–25 | No website or basic site only = 25, decent site no automation = 15, already tech-savvy = 0 |
| **Contactability** | 0–15 | Direct email found = 15, phone only = 8, contact form only = 3, none = 0 |

**Tier thresholds:**
- `hot` >= 70
- `warm` 40-69
- `discard` < 40 (or below `min_score` param)

**Anti-hallucination cap:** If data is sparse (fewer than 3 confirmed fields), cap score at 45 regardless of other signals. This prevents the model from confidently scoring leads it barely knows anything about.

### Step 6 — Write Output

The model writes two files using the `write_file` tool:

**Run output** — `output/leads_{location_slug}_{niche_slug}_{YYYY-MM-DD}.csv`  
Sorted by score descending. Truncated to `max_leads` if needed.

**CSV columns:**
```
timestamp, name, company, role, email, phone, website,
source_url, source_platform, niche_fit_score, size_score,
tech_gap_score, contactability_score, total_score, tier,
notes, status
```

### Step 7 — Persist State

The model **appends** all passing leads (tier = hot or warm) to `data/scraped_log.csv` using the `write_file` tool. This is the feedback loop that prevents re-finding the same leads on future runs.

`scraped_log.csv` schema (append-only — never delete rows):
```
date_added, email, company_normalised, status
```

Status values: `CONTACTED`, `REPLIED`, `CONVERTED`, `DISCARD`, `BLACKLISTED`  
New leads are appended with status = `NEW`.

---

## 5. Tool Definitions

Two custom tools are defined in `config.py` and passed into every API call alongside the native `web_search` tool.

### `read_file`
```python
{
    "name": "read_file",
    "description": "Read the full contents of a file. Use this to load scraped_log.csv at the start of each run.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file, e.g. data/scraped_log.csv"
            }
        },
        "required": ["path"]
    }
}
```

### `write_file`
```python
{
    "name": "write_file",
    "description": "Write content to a file. Use append=true to add rows to scraped_log.csv without overwriting it.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Relative path to the file"
            },
            "content": {
                "type": "string",
                "description": "The full text content to write"
            },
            "append": {
                "type": "boolean",
                "description": "If true, append to the file instead of overwriting. Default false."
            }
        },
        "required": ["path", "content"]
    }
}
```

**Tool execution is handled in `main.py`** in the agentic loop — the model returns a tool call, Python executes it, the result is fed back to the model, and the loop continues until the model stops calling tools.

---

## 6. main.py — Thin Wrapper

`main.py` does four things only:

1. **Collect config** via `get_user_config()` — isolated for GUI swap later
2. **Load state** — read `scraped_log.csv` and inject into first user message
3. **Run the agentic loop** — call Claude, handle tool calls, feed results back, repeat
4. **Print summary** — final counts from the model's last message

### Agentic loop pattern
```python
messages = [{"role": "user", "content": first_user_message}]

while True:
    response = client.messages.create(
        model=MODEL,
        system=system_prompt,
        tools=TOOLS,
        messages=messages,
        max_tokens=4096
    )

    # Append assistant response to history
    messages.append({"role": "assistant", "content": response.content})

    # If no tool calls, model is done
    if response.stop_reason == "end_turn":
        break

    # Handle tool calls
    tool_results = []
    for block in response.content:
        if block.type == "tool_use":
            result = execute_tool(block.name, block.input)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result
            })

    # Feed tool results back
    messages.append({"role": "user", "content": tool_results})
```

### First user message template
```
Run the lead generation pipeline with these parameters:

- Niche: {niche}
- Location: {location}
- Min leads: {min_leads}
- Max leads: {max_leads}
- Min score: {min_score}

Current scraped_log.csv contents (your deduplication state):
---
{scraped_log_contents}
---

Begin with Step 1: load the above log into your seen_emails and seen_companies sets.
Then proceed through all pipeline steps in order.
```

---

## 7. System Prompt (`prompts/system.md`)

The system prompt is the entire agent. It must contain:

- Your role and goal
- All 7 pipeline steps in order with exact instructions
- The company normalisation function described precisely (strip suffixes list must match Python implementation exactly)
- The 4-dimension scoring rubric with per-dimension breakdowns
- Anti-hallucination rules: null for unconfirmed data, score cap at 45 for sparse leads
- Tool usage rules: when to use `web_search` vs `read_file` vs `write_file`
- Output format: exact CSV column order, filename convention, sort order
- Persistence rules: what gets written to `scraped_log.csv` and when
- Termination: model must end with a plain-text summary of counts

**The system prompt is a living document.** Adjust search query templates, scoring weights, and niche-specific instructions here without touching Python code.

---

## 8. Key Design Patterns to Preserve

| Pattern | Implementation |
|---|---|
| **Deduplication persistence** | Append-only CSV as a set store; re-read on every run via tool call |
| **Company normalisation** | Strip legal suffixes before set lookup — handles name variations. Logic described identically in system prompt and Python |
| **Parameterised prompting** | Runtime params injected in the first user message, parsed by the model |
| **Anti-hallucination** | Explicit null instruction + score cap (45) when data is sparse |
| **GUI abstraction** | All `input()` calls isolated in `get_user_config()` — swap for Tkinter/web later |
| **Blacklist** | Pre-seeded rows in `scraped_log.csv` with `status = BLACKLISTED` |

**Critical gotcha:** The normalisation function must be described **identically** in both the ingestion path (when the model writes to the log) and the lookup path (when checking new leads). If the model strips "Ltd" on write but not on lookup, deduplication breaks.

---

## 9. scraped_log.csv — Initial Seed File

Create this file manually before first run. Add any companies you never want to contact as blacklist rows:

```csv
date_added,email,company_normalised,status
2026-05-06,,competitor cafe,BLACKLISTED
2026-05-06,,another agency,BLACKLISTED
```

Leave it otherwise empty. The model appends to it after every run.

---

## 10. Build Order for Claude Code

1. `requirements.txt`
2. `.env.example`
3. `config.py` (model name, tool definitions, defaults)
4. `prompts/system.md` (the full agent system prompt)
5. `main.py` (wrapper + agentic loop)
6. `data/scraped_log.csv` (seed file with headers only)
7. `README.md`

7 files total. This is dramatically simpler than v1.

---

## 11. Code Style Requirements

- `main.py` must be heavily commented — every function has a docstring
- No async — sequential and synchronous only
- All API keys via `.env` — never hardcoded
- `get_user_config()` is the **only** place for `input()` calls
- `execute_tool()` must handle unknown tool names gracefully — log and return error string
- Python 3.10+ compatible

---

## 12. Error Handling Rules

- If `scraped_log.csv` does not exist, create it with headers and continue
- If a tool call returns an error, feed the error back to the model as the tool result — let the model decide whether to retry or skip
- If the model exceeds `max_tokens` mid-run, print a warning and save whatever the model wrote before stopping
- Never crash on a single lead failure — the model handles per-lead errors itself via the null instruction

---

## 13. Future Roadmap (Do Not Build Now)

| Phase | Feature |
|---|---|
| v1.1 | Tkinter GUI replacing `get_user_config()` |
| v1.2 | Status update tool — mark leads as CONTACTED/REPLIED from CLI |
| v1.3 | Personalised email opener column — add to scoring step in system prompt |
| v2.0 | Outreach agent — reads output CSV, drafts and sends cold emails |
| v2.1 | Multi-niche runs — loop `get_user_config()` to batch multiple searches |

---

## 14. Definition of Done

- [ ] `python main.py` runs end-to-end with no errors
- [ ] Model correctly loads and parses `scraped_log.csv` state
- [ ] At least 1 real lead found and extracted per source (Yelp, Reddit)
- [ ] Deduplication correctly skips a manually injected duplicate in the log
- [ ] Output CSV written to `output/` with all columns and correct filename
- [ ] `scraped_log.csv` updated with new leads after run
- [ ] Score cap of 45 applies when fewer than 3 fields confirmed
- [ ] `get_user_config()` is the only function containing `input()` calls

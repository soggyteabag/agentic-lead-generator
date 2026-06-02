# Claude Code — Initialising Prompt v2.0
## Lead Generator — LLM Pipeline Architecture

---

## Opening Prompt

Paste this as your **first message** when opening the project in Claude Code:

---

```
You are building a Python-wrapped LLM pipeline lead generation tool.

The full technical specification is in LEAD_GENERATOR_SPEC.md in the project root.
Read that file completely before writing a single line of code.

This is NOT a traditional scraper. The architecture is:
- main.py is a thin wrapper (~100 lines)
- The entire agent logic lives in prompts/system.md
- Claude (via the Anthropic API) orchestrates all pipeline steps using tools
- Python executes tool calls and feeds results back — nothing else

Your job is to build all 7 files in the exact order listed in Section 10 of the spec.

Rules you must follow throughout this build:

1. Read LEAD_GENERATOR_SPEC.md fully before starting.
2. Build one file at a time in the order listed in Section 10.
3. After writing each file, stop and tell me:
   - What file you just wrote
   - What it does in one sentence
   - What you will write next
   Then wait for me to say "continue" before moving on.
4. main.py must be heavily commented. Every function needs a docstring.
5. Never use async. All code must be synchronous and sequential.
6. The ANTHROPIC_API_KEY must be loaded from .env only. Never hardcode it.
7. get_user_config() is the only function allowed to call input().
   Do not call input() anywhere else in the codebase.
8. execute_tool() must handle unknown tool names gracefully — log and return
   an error string. Never raise an unhandled exception.
9. If scraped_log.csv does not exist on startup, create it with headers and continue.
10. The system prompt in prompts/system.md must describe the company normalisation
    logic with the exact same suffix list used everywhere else. Consistency is critical
    for deduplication to work correctly.

When you are ready, confirm you have read the spec, then tell me what the first
file is and what it will contain. Wait for me to say "continue".
```

---

## Mid-Build Override Commands

Use these if Claude Code drifts or needs redirecting:

**If it adds extra files or dependencies:**
> "Stop. The spec defines exactly 7 files and 2 pip dependencies. Do not add anything else. Re-read Section 2 and 3."

**If it starts building a traditional scraper instead of the LLM pipeline:**
> "Stop. This is not a scraper. main.py must not contain any web requests or HTML parsing. All of that is handled by the model via tool calls. Re-read Section 1."

**If the agentic loop looks wrong:**
> "Re-read Section 6 of the spec. The loop must continue until stop_reason is end_turn. Tool results must be fed back as a user message with type tool_result."

**If the system prompt is thin or missing steps:**
> "The system prompt in prompts/system.md is the entire agent. It must include all 7 pipeline steps, the full scoring rubric, normalisation rules, anti-hallucination cap, and CSV output format. Expand it to cover everything in Section 4 and 7."

**To test a specific file before continuing:**
> "Before moving on, write me a one-line terminal command to verify [filename] is syntactically valid."

---

## First-Time Setup Checklist

Complete before running `python main.py` for the first time:

- [ ] `pip install -r requirements.txt`
- [ ] Copy `.env.example` to `.env`
- [ ] Add your `ANTHROPIC_API_KEY` (console.anthropic.com → API Keys)
- [ ] Confirm `data/scraped_log.csv` exists with headers
- [ ] Optionally add blacklist rows to `scraped_log.csv`

---

## Test Run (First Validation)

```
Niche:     coffee shops
Location:  Manchester UK
Min leads: 5
Max leads: 10
Min score: 40
```

Use a low min_score and small lead count on the first run to confirm the pipeline completes end-to-end before scaling up.

---

## After the Build — Definition of Done Prompt

Once all 7 files are built, paste this:

```
We have finished building. Please go through the Definition of Done checklist
in Section 14 of LEAD_GENERATOR_SPEC.md and confirm each item passes.

For any item that cannot be confirmed by reading the code, tell me what manual
test I should run to verify it. If anything fails, fix it before we finish.
```

---

## Iterating on the System Prompt

After your first real run, you will likely want to tune the agent. Do this by editing `prompts/system.md` directly — no Python changes needed.

Common tuning prompts for Claude Code:

**To improve lead quality:**
> "Edit prompts/system.md to add more specific search query templates for [niche].
> The new queries should target owner-operated businesses specifically."

**To adjust scoring:**
> "Edit the scoring rubric in prompts/system.md. Increase the weight of Contactability
> from 15 to 25 and reduce Niche fit from 35 to 25. Keep the total at 100."

**To add a new source:**
> "Add a new retrieval source to prompts/system.md: Facebook business pages.
> Search query template: site:facebook.com/pages {niche} {location}.
> Add facebook as a valid value for source_platform in the extraction JSON."

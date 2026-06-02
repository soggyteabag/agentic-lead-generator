"""
main.py — Thin wrapper for the agentic lead generation pipeline.

Architecture
------------
Python does four things only:
  1. Collect runtime config from the user (get_user_config)
  2. Load the system prompt and scraped-log state
  3. Run the agentic loop — call Claude, execute tool calls, feed results back
  4. Print the model's final summary

All pipeline logic (search, extract, deduplicate, score, write) lives in
prompts/system.md and is orchestrated entirely by the model. Python never
scores a lead, writes a CSV row, or decides what to search for.

Usage
-----
  python main.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
import anthropic

from config import (
    MODEL,
    TOOLS,
    SCRAPED_LOG_PATH,
    SCRAPED_LOG_HEADERS,
    SYSTEM_PROMPT_PATH,
    OUTPUT_DIR,
    DATA_DIR,
    DEFAULT_MIN_LEADS,
    DEFAULT_MAX_LEADS,
    DEFAULT_MIN_SCORE,
)


# ---------------------------------------------------------------------------
# Config collection
# ---------------------------------------------------------------------------

def get_user_config() -> dict:
    """
    Collect runtime parameters interactively from the user via stdin.

    This is the ONLY function in the codebase that calls input(). Isolating
    all input() calls here means swapping in a GUI (Tkinter, web form, etc.)
    later requires changing only this function — nothing else in the pipeline.

    Returns:
        dict with keys:
            niche      (str)  — target business type, e.g. "plumber"
            location   (str)  — target geography, e.g. "Manchester"
            min_leads  (int)  — minimum number of leads to find before stopping
            max_leads  (int)  — maximum rows to write to the output CSV
            min_score  (int)  — ICP score threshold; leads below this are discarded
    """
    print("\n=== Lead Generator ===\n")

    niche = input("Target niche (e.g. 'plumber', 'personal trainer'): ").strip()
    if not niche:
        print("ERROR: Niche cannot be empty.")
        sys.exit(1)

    location = input("Target location (e.g. 'Manchester', 'London'): ").strip()
    if not location:
        print("ERROR: Location cannot be empty.")
        sys.exit(1)

    min_leads_raw = input(f"Minimum leads to find [{DEFAULT_MIN_LEADS}]: ").strip()
    min_leads = int(min_leads_raw) if min_leads_raw else DEFAULT_MIN_LEADS

    max_leads_raw = input(f"Maximum leads to return [{DEFAULT_MAX_LEADS}]: ").strip()
    max_leads = int(max_leads_raw) if max_leads_raw else DEFAULT_MAX_LEADS

    min_score_raw = input(f"Minimum ICP score to include [{DEFAULT_MIN_SCORE}]: ").strip()
    min_score = int(min_score_raw) if min_score_raw else DEFAULT_MIN_SCORE

    print(
        f"\nRunning: {niche!r} in {location!r} | "
        f"min_leads={min_leads}, max_leads={max_leads}, min_score={min_score}\n"
    )

    return {
        "niche": niche,
        "location": location,
        "min_leads": min_leads,
        "max_leads": max_leads,
        "min_score": min_score,
    }


# ---------------------------------------------------------------------------
# Asset loading
# ---------------------------------------------------------------------------

def load_system_prompt() -> str:
    """
    Load the agent system prompt from prompts/system.md.

    The system prompt IS the agent — all pipeline logic, scoring rules,
    deduplication algorithm, and output format instructions live there.
    Editing the system prompt changes agent behaviour without touching Python.

    Returns:
        Full contents of prompts/system.md as a string.

    Raises:
        SystemExit if the file is missing (pipeline cannot run without it).
    """
    path = Path(SYSTEM_PROMPT_PATH)
    if not path.exists():
        print(f"ERROR: System prompt not found at '{SYSTEM_PROMPT_PATH}'. Cannot continue.")
        sys.exit(1)
    return path.read_text(encoding="utf-8")


def load_scraped_log() -> str:
    """
    Load data/scraped_log.csv and return its full contents as a string.

    This is the persistence layer. The model receives these contents in the
    first user message and uses them to build its deduplication sets
    (seen_emails, seen_companies) before searching for new leads.

    If the file does not exist (first run), it is created with the correct
    CSV headers so the model receives a valid (empty) log and the pipeline
    can proceed normally.

    Returns:
        Full CSV contents including the header row, as a string.
    """
    path = Path(SCRAPED_LOG_PATH)

    if not path.exists():
        # First run — create the log file with headers and continue.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SCRAPED_LOG_HEADERS, encoding="utf-8")
        print(f"Created new scraped log at '{SCRAPED_LOG_PATH}'")

    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------

def execute_tool(name: str, inputs: dict) -> str:
    """
    Execute a tool call issued by the model and return the result as a string.

    Python handles two custom tools: read_file and write_file. The native
    web_search tool is processed server-side by Anthropic's API and should
    never reach this function; it is handled gracefully if it does.

    Returning an error string (rather than raising) keeps the agentic loop
    alive — the model receives the error as its tool result and can decide
    whether to retry, skip the lead, or stop gracefully.

    Args:
        name:   Tool name as returned by the model in the tool_use block.
        inputs: Tool input dict as returned by the model.

    Returns:
        A string result to be fed back to the model as a tool_result message.
        Never raises an unhandled exception.
    """
    try:
        # ------------------------------------------------------------------
        # read_file — read any local file and return its contents.
        # The model uses this to re-read scraped_log.csv if needed mid-run.
        # ------------------------------------------------------------------
        if name == "read_file":
            file_path = inputs.get("path", "")
            try:
                return Path(file_path).read_text(encoding="utf-8")
            except FileNotFoundError:
                return f"ERROR: file not found: '{file_path}'"
            except OSError as exc:
                return f"ERROR reading '{file_path}': {exc}"

        # ------------------------------------------------------------------
        # write_file — write or append content to a local file.
        # The model uses this to create the output CSV and to append rows
        # to scraped_log.csv after a successful run.
        # ------------------------------------------------------------------
        elif name == "write_file":
            file_path = inputs.get("path", "")
            content = inputs.get("content", "")
            append = inputs.get("append", False)

            path_obj = Path(file_path)
            # Create any missing parent directories (e.g. output/, data/).
            path_obj.parent.mkdir(parents=True, exist_ok=True)

            mode = "a" if append else "w"
            with path_obj.open(mode, encoding="utf-8") as fh:
                fh.write(content)

            action = "Appended to" if append else "Wrote"
            return f"OK: {action} '{file_path}'"

        # ------------------------------------------------------------------
        # web_search — native Anthropic tool, handled server-side.
        # This branch should not be reached in normal operation.
        # ------------------------------------------------------------------
        elif name == "web_search":
            # The web_search tool is executed by Anthropic's infrastructure,
            # not by Python. If it appears here something unexpected happened.
            print("WARNING: web_search reached execute_tool — this is unexpected.")
            return "ERROR: web_search is a server-side tool and cannot be executed by Python."

        # ------------------------------------------------------------------
        # Unknown tool — log it and return an error for the model to handle.
        # ------------------------------------------------------------------
        else:
            print(f"WARNING: model called unknown tool '{name}' — returning error to model")
            return (
                f"ERROR: unknown tool '{name}'. "
                f"Available custom tools: read_file, write_file."
            )

    except Exception as exc:
        # Belt-and-braces catch — never let a tool execution abort the loop.
        print(f"WARNING: unexpected error executing tool '{name}': {exc}")
        return f"ERROR: unexpected error in tool '{name}': {exc}"


# ---------------------------------------------------------------------------
# Agentic loop
# ---------------------------------------------------------------------------

def run_pipeline(
    config: dict,
    system_prompt: str,
    scraped_log: str,
    client: anthropic.Anthropic,
) -> None:
    """
    Run the full agentic lead generation pipeline.

    Builds the first user message by injecting runtime config and the current
    scraped-log state, then enters the agentic loop:

        call Claude → append response → execute tool calls → append results → repeat

    The loop continues until the model signals end_turn (no more tool calls).
    All pipeline decisions (what to search, which leads to keep, how to score)
    are made by the model — Python only dispatches tool calls and passes results.

    Args:
        config:        Dict from get_user_config().
        system_prompt: Contents of prompts/system.md.
        scraped_log:   Contents of data/scraped_log.csv (deduplication state).
        client:        Authenticated anthropic.Anthropic() client instance.
    """
    # Build the first user message.
    # The scraped log is injected directly so the model can load its dedup
    # sets immediately without needing an extra read_file round-trip.
    first_user_message = (
        f"Run the lead generation pipeline with these parameters:\n\n"
        f"- Niche: {config['niche']}\n"
        f"- Location: {config['location']}\n"
        f"- Min leads: {config['min_leads']}\n"
        f"- Max leads: {config['max_leads']}\n"
        f"- Min score: {config['min_score']}\n\n"
        f"Current scraped_log.csv contents (your deduplication state):\n"
        f"---\n"
        f"{scraped_log}\n"
        f"---\n\n"
        f"Begin with Step 1: load the above log into your seen_emails and "
        f"seen_companies sets.\n"
        f"Then proceed through all pipeline steps in order."
    )

    messages = [{"role": "user", "content": first_user_message}]

    print("Pipeline started. Model is running...\n")

    # ---------------------------------------------------------------------------
    # Agentic loop
    #
    # Each iteration:
    #   1. Call the Claude API with the full message history and tools
    #   2. Append the assistant response to the conversation history
    #   3. If stop_reason is end_turn, the model is done — exit the loop
    #   4. Otherwise, execute every tool_use block in the response
    #   5. Append all tool results as a single user message
    #   6. Repeat
    # ---------------------------------------------------------------------------
    response = None  # initialised here so it's accessible after the loop

    while True:
        response = client.messages.create(
            model=MODEL,
            system=system_prompt,
            tools=TOOLS,
            messages=messages,
            max_tokens=4096,
        )

        # Preserve the full content list (including tool_use blocks) in the
        # message history. The model correlates tool results with its own
        # tool_use IDs — the history must be intact for this to work.
        messages.append({"role": "assistant", "content": response.content})

        # Model has finished — no more tool calls.
        if response.stop_reason == "end_turn":
            break

        # Model hit the token limit mid-run — output may be incomplete.
        if response.stop_reason == "max_tokens":
            print("WARNING: model hit max_tokens limit mid-run. Output may be incomplete.")
            break

        # Collect and execute all tool_use blocks in this response turn.
        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                print(f"  [tool] {block.name}({list(block.input.keys())})")
                result = execute_tool(block.name, block.input)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result,
                })

        # Feed all tool results back in a single user turn.
        # (The API requires tool results to follow immediately after the
        # assistant message that contained the corresponding tool_use blocks.)
        if tool_results:
            messages.append({"role": "user", "content": tool_results})

    # ---------------------------------------------------------------------------
    # Print the model's plain-text summary from its final message.
    # ---------------------------------------------------------------------------
    print("\n=== Pipeline Complete ===\n")
    if response is not None:
        for block in response.content:
            if hasattr(block, "text"):
                print(block.text)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """
    Entry point for the lead generation pipeline.

    Sequence:
      1. Load .env so ANTHROPIC_API_KEY is available in the environment
      2. Verify the API key is present — exit clearly if not
      3. Ensure output/ and data/ directories exist
      4. Collect runtime config from the user (the only place input() is called)
      5. Load the system prompt and current scraped-log state
      6. Create the Anthropic client and run the pipeline
    """
    # Step 1 — load .env (must happen before reading ANTHROPIC_API_KEY).
    load_dotenv()

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print(
            "ERROR: ANTHROPIC_API_KEY is not set.\n"
            "Copy .env.example to .env and paste your Anthropic API key."
        )
        sys.exit(1)

    # Step 2 — ensure output/ and data/ directories exist before the model
    # tries to write files into them.
    Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
    Path(DATA_DIR).mkdir(parents=True, exist_ok=True)

    # Step 3 — collect runtime parameters (the only input() calls in the codebase).
    config = get_user_config()

    # Step 4 — load static assets.
    system_prompt = load_system_prompt()
    scraped_log = load_scraped_log()

    # Step 5 — create the Anthropic client.
    # anthropic.Anthropic() picks up ANTHROPIC_API_KEY from the environment
    # automatically (set by load_dotenv above).
    client = anthropic.Anthropic()

    # Step 6 — run the pipeline.
    run_pipeline(config, system_prompt, scraped_log, client)


if __name__ == "__main__":
    main()

"""
integrations/salesforce.py — Salesforce output node for the lead pipeline.

What it does
------------
Reads a lead CSV produced by the pipeline (the 17-column format from
prompts/system.md Step 6), keeps only leads scoring at or above a threshold,
and for each one builds a Salesforce record chain:

    Account  (from Company / Website)
      └─ Contact      (Name, Title, Email, Phone, LeadSource)
      └─ Opportunity  (Stage, CloseDate, LeadSource, Lead Score)
           └─ Task    (follow-up, due in a few days)

Credentials are OPTIONAL — this node ships dormant
--------------------------------------------------
There are three run modes, chosen automatically (or forced via flags):

  • live      — only if SF_USERNAME / SF_PASSWORD / SF_SECURITY_TOKEN are set in
                the environment AND `simple-salesforce` is installed. Creates the
                records in your org.
  • dry-run   — the default when no credentials are present. Prints exactly what
                it WOULD create. Makes no network calls and needs no packages.
  • export    — `--export-csv` writes Salesforce Data Loader-ready CSVs (one per
                object) and never touches the API.

This means anyone can clone the repo and immediately see the node work in
dry-run mode, then activate a real sync by adding their own credentials.

Usage
-----
    python -m integrations.salesforce                       # latest output CSV
    python -m integrations.salesforce --input output/leads_x.csv
    python -m integrations.salesforce --threshold 80        # override cutoff
    python -m integrations.salesforce --dry-run             # force dry-run
    python -m integrations.salesforce --export-csv          # write import CSVs

Setup for a live sync
---------------------
  1. Create a custom Number field on Opportunity whose API name matches
     SF_LEAD_SCORE_FIELD in config.py (default: Lead_Score__c).
  2. Get your Salesforce security token (Settings -> Reset My Security Token).
  3. Copy .env.example to .env and fill SF_USERNAME / SF_PASSWORD /
     SF_SECURITY_TOKEN (and SF_DOMAIN=test for a sandbox).
  4. pip install simple-salesforce
"""

import argparse
import csv
import os
import sys
from datetime import date, timedelta
from pathlib import Path

# python-dotenv is already a project dependency; load .env if available so the
# Salesforce credentials become visible in os.environ. Degrade gracefully if it
# is not installed (dry-run / export do not need it).
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover - dotenv is an optional convenience here
    pass

from config import (
    OUTPUT_DIR,
    SF_SYNC_THRESHOLD,
    SF_OPPORTUNITY_STAGE,
    SF_CLOSE_DATE_DAYS,
    SF_LEAD_SCORE_FIELD,
    SF_TASK_SUBJECT,
    SF_TASK_DUE_DAYS,
    SF_DOMAIN,
    SF_EXPORT_DIR,
)

# Fallback demo fixture so the node is runnable with zero real data.
SAMPLE_INPUT = "examples/sample_leads.csv"

# Map the pipeline's source_platform values onto Salesforce LeadSource picklist
# values. Anything not listed falls back to "Other". Adjust to match the
# picklist configured in your org.
LEAD_SOURCE_MAP = {
    "web": "Web",
    "yelp": "Other",
    "reddit": "Other",
}


# ---------------------------------------------------------------------------
# Input selection and loading
# ---------------------------------------------------------------------------

def select_input(explicit: str | None) -> Path:
    """
    Decide which lead CSV to read.

    Order of preference:
      1. An explicit --input path, if given.
      2. The most recently modified output/leads_*.csv.
      3. The bundled examples/sample_leads.csv demo fixture.

    Args:
        explicit: Value of --input, or None.

    Returns:
        Path to the CSV to load.

    Raises:
        SystemExit if no usable input file can be found.
    """
    if explicit:
        path = Path(explicit)
        if not path.exists():
            print(f"ERROR: input file not found: '{explicit}'")
            sys.exit(1)
        return path

    candidates = sorted(
        Path(OUTPUT_DIR).glob("leads_*.csv"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if candidates:
        return candidates[0]

    sample = Path(SAMPLE_INPUT)
    if sample.exists():
        print(f"No output/leads_*.csv found — using demo fixture '{SAMPLE_INPUT}'.")
        return sample

    print(
        "ERROR: no lead CSV to sync. Run the pipeline first (writes to output/),\n"
        f"or pass --input PATH. Looked in '{OUTPUT_DIR}/' and '{SAMPLE_INPUT}'."
    )
    sys.exit(1)


def load_leads(path: Path) -> list[dict]:
    """
    Load all lead rows from a pipeline output CSV.

    Args:
        path: CSV path (17-column schema from prompts/system.md Step 6).

    Returns:
        A list of dict rows keyed by the CSV header names.
    """
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def filter_leads(leads: list[dict], threshold: int) -> list[dict]:
    """
    Keep only leads whose total_score is a number >= threshold.

    Rows with a missing or non-numeric total_score are skipped (the pipeline
    always writes an integer, but we guard against hand-edited files).

    Args:
        leads:     All loaded rows.
        threshold: Minimum total_score to qualify.

    Returns:
        The qualifying subset, preserving order.
    """
    kept = []
    for lead in leads:
        raw = (lead.get("total_score") or "").strip()
        try:
            score = int(raw)
        except ValueError:
            continue
        if score >= threshold:
            kept.append(lead)
    return kept


# ---------------------------------------------------------------------------
# Record building (system-agnostic intermediate representation)
# ---------------------------------------------------------------------------

def split_name(name: str | None, company: str) -> tuple[str, str]:
    """
    Split a contact's full name into (first, last) for Salesforce.

    Salesforce requires Contact.LastName, so we always return a non-empty last
    name: if no person name was captured we fall back to the company name.

    Args:
        name:    The lead's `name` field (may be None/empty).
        company: The lead's company, used as a last-name fallback.

    Returns:
        (first_name, last_name)
    """
    name = (name or "").strip()
    if not name:
        return "", (company.strip() or "Unknown")
    parts = name.split()
    if len(parts) == 1:
        return "", parts[0]
    return parts[0], " ".join(parts[1:])


def build_record(lead: dict) -> dict:
    """
    Convert one lead row into a system-agnostic record bundle.

    The returned dict holds the Account, Contact, Opportunity and Task field
    sets keyed by Salesforce field API names, plus reference keys used for
    linking in dry-run/export modes. Live mode replaces those references with
    real record IDs as it creates each object.

    Args:
        lead: One row from the output CSV.

    Returns:
        {"company", "website", "contact", "opportunity", "task"}
    """
    company = (lead.get("company") or "").strip() or "Unknown Company"
    website = (lead.get("website") or "").strip()
    first, last = split_name(lead.get("name"), company)
    lead_source = LEAD_SOURCE_MAP.get(
        (lead.get("source_platform") or "").strip().lower(), "Other"
    )
    score = int((lead.get("total_score") or "0").strip() or 0)

    today = date.today()
    close_date = (today + timedelta(days=SF_CLOSE_DATE_DAYS)).isoformat()
    due_date = (today + timedelta(days=SF_TASK_DUE_DAYS)).isoformat()

    contact = {
        "FirstName": first,
        "LastName": last,
        "Title": (lead.get("role") or "").strip(),
        "Email": (lead.get("email") or "").strip(),
        "Phone": (lead.get("phone") or "").strip(),
        "LeadSource": lead_source,
    }
    opportunity = {
        "Name": f"{company} - New Opportunity",
        "StageName": SF_OPPORTUNITY_STAGE,
        "CloseDate": close_date,
        "LeadSource": lead_source,
        SF_LEAD_SCORE_FIELD: score,
    }
    task = {
        "Subject": SF_TASK_SUBJECT.format(company=company),
        "ActivityDate": due_date,
        "Status": "Not Started",
        "Priority": "Normal",
    }
    return {
        "company": company,
        "website": website,
        "contact": contact,
        "opportunity": opportunity,
        "task": task,
    }


# ---------------------------------------------------------------------------
# Mode: dry-run
# ---------------------------------------------------------------------------

def run_dry(records: list[dict]) -> None:
    """
    Print the Salesforce records that WOULD be created. No network calls.

    Args:
        records: Output of build_record() for each qualifying lead.
    """
    print("\n=== DRY RUN - no Salesforce credentials detected ===")
    print("The following records would be created (set SF_* env vars to go live):\n")
    for i, rec in enumerate(records, 1):
        c, o, t = rec["contact"], rec["opportunity"], rec["task"]
        print(f"[{i}] {rec['company']}")
        print(f"    Account      Name={rec['company']!r} Website={rec['website']!r}")
        print(
            f"    Contact      {c['FirstName']} {c['LastName']}".rstrip()
            + f" | Title={c['Title']!r} Email={c['Email']!r}"
            + f" Phone={c['Phone']!r} LeadSource={c['LeadSource']!r}"
        )
        print(
            f"    Opportunity  Name={o['Name']!r} Stage={o['StageName']!r}"
            + f" Close={o['CloseDate']} {SF_LEAD_SCORE_FIELD}={o[SF_LEAD_SCORE_FIELD]}"
        )
        print(f"    Task         Subject={t['Subject']!r} Due={t['ActivityDate']}\n")
    print(f"Dry run complete. {len(records)} lead(s) would be synced.")


# ---------------------------------------------------------------------------
# Mode: live
# ---------------------------------------------------------------------------

def _soql_escape(value: str) -> str:
    """Escape a string for safe inclusion in a SOQL literal."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def get_salesforce_client():
    """
    Build an authenticated simple-salesforce client from environment variables.

    simple-salesforce is imported lazily so dry-run and export modes work even
    when the package is not installed.

    Returns:
        A Salesforce client instance.

    Raises:
        SystemExit with a helpful message if the package is missing.
    """
    try:
        from simple_salesforce import Salesforce
    except ImportError:
        print(
            "ERROR: live sync needs 'simple-salesforce'. Install it with:\n"
            "    pip install simple-salesforce\n"
            "Or run without credentials for a dry-run, or use --export-csv."
        )
        sys.exit(1)

    return Salesforce(
        username=os.environ["SF_USERNAME"],
        password=os.environ["SF_PASSWORD"],
        security_token=os.environ["SF_SECURITY_TOKEN"],
        domain=os.environ.get("SF_DOMAIN", SF_DOMAIN),
    )


def upsert_account(sf, company: str, website: str) -> str:
    """
    Find an Account by exact name or create it, returning its Id.

    Args:
        sf:      Authenticated Salesforce client.
        company: Account name.
        website: Account website (set only on create).

    Returns:
        The Account Id.
    """
    query = f"SELECT Id FROM Account WHERE Name = '{_soql_escape(company)}' LIMIT 1"
    result = sf.query(query)
    if result["records"]:
        return result["records"][0]["Id"]
    fields = {"Name": company}
    if website:
        fields["Website"] = website
    return sf.Account.create(fields)["id"]


def run_live(records: list[dict], sf) -> None:
    """
    Create the Account -> Contact -> Opportunity -> Task chain for each lead.

    Per-lead failures are logged and skipped so one bad row never aborts the
    whole sync.

    Args:
        records: Output of build_record() for each qualifying lead.
        sf:      Authenticated Salesforce client.
    """
    print("\n=== LIVE SYNC — creating records in Salesforce ===\n")
    created = 0
    for rec in records:
        company = rec["company"]
        try:
            account_id = upsert_account(sf, company, rec["website"])

            contact_fields = {k: v for k, v in rec["contact"].items() if v != ""}
            contact_fields["AccountId"] = account_id
            contact_id = sf.Contact.create(contact_fields)["id"]

            opp_fields = dict(rec["opportunity"])
            opp_fields["AccountId"] = account_id
            opp_id = sf.Opportunity.create(opp_fields)["id"]

            task_fields = dict(rec["task"])
            task_fields["WhoId"] = contact_id   # related Contact
            task_fields["WhatId"] = opp_id       # related Opportunity
            sf.Task.create(task_fields)

            created += 1
            print(f"  [OK]   {company}: Account+Contact+Opportunity+Task created")
        except Exception as exc:  # noqa: BLE001 - keep the batch alive
            print(f"  [FAIL] {company}: {exc}")
    print(f"\nLive sync complete. {created}/{len(records)} lead(s) synced.")


# ---------------------------------------------------------------------------
# Mode: CSV export (Salesforce Data Loader)
# ---------------------------------------------------------------------------

def run_export(records: list[dict], export_root: str) -> None:
    """
    Write Salesforce Data Loader-ready CSVs, one file per object.

    A natural-key column (AccountName / company / email) is included so the
    relationships can be re-established at import time: load accounts.csv first,
    then contacts/opportunities (matched on Account Name), then tasks.

    Args:
        records:     Output of build_record() for each qualifying lead.
        export_root: Base directory; a dated subfolder is created inside it.
    """
    out_dir = Path(export_root) / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)

    def write(name: str, headers: list[str], rows: list[dict]) -> None:
        target = out_dir / name
        with target.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers)
            writer.writeheader()
            writer.writerows(rows)
        print(f"  wrote {target} ({len(rows)} rows)")

    accounts, contacts, opportunities, tasks = [], [], [], []
    for rec in records:
        company = rec["company"]
        accounts.append({"Name": company, "Website": rec["website"]})
        contacts.append({"AccountName": company, **rec["contact"]})
        opportunities.append({"AccountName": company, **rec["opportunity"]})
        tasks.append(
            {
                "AccountName": company,
                "ContactEmail": rec["contact"]["Email"],
                **rec["task"],
            }
        )

    print("\n=== CSV EXPORT - Salesforce Data Loader files ===\n")
    write("accounts.csv", ["Name", "Website"], accounts)
    write(
        "contacts.csv",
        ["AccountName", "FirstName", "LastName", "Title", "Email", "Phone", "LeadSource"],
        contacts,
    )
    write(
        "opportunities.csv",
        ["AccountName", "Name", "StageName", "CloseDate", "LeadSource", SF_LEAD_SCORE_FIELD],
        opportunities,
    )
    write(
        "tasks.csv",
        ["AccountName", "ContactEmail", "Subject", "ActivityDate", "Status", "Priority"],
        tasks,
    )
    print(
        f"\nExport complete. Import order: accounts -> contacts/opportunities -> tasks.\n"
        f"Files: {out_dir}"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def has_credentials() -> bool:
    """Return True if all required Salesforce env vars are present and non-empty."""
    return all(os.environ.get(k) for k in ("SF_USERNAME", "SF_PASSWORD", "SF_SECURITY_TOKEN"))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Sync above-threshold leads from a pipeline CSV into Salesforce."
    )
    parser.add_argument("--input", help="Lead CSV to read (default: latest output/leads_*.csv)")
    parser.add_argument(
        "--threshold",
        type=int,
        default=SF_SYNC_THRESHOLD,
        help=f"Minimum total_score to sync (default: {SF_SYNC_THRESHOLD})",
    )
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run (never call the API)")
    parser.add_argument(
        "--export-csv", action="store_true", help="Write Salesforce import CSVs instead of syncing"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """
    Entry point.

    Sequence: pick input CSV -> load -> filter by threshold -> build records ->
    dispatch to export / live / dry-run depending on flags and credentials.
    """
    args = parse_args(argv)

    input_path = select_input(args.input)
    leads = load_leads(input_path)
    qualifying = filter_leads(leads, args.threshold)

    print(
        f"Input: {input_path}\n"
        f"Leads loaded: {len(leads)} | "
        f"above threshold ({args.threshold}): {len(qualifying)}"
    )

    if not qualifying:
        print("Nothing to sync - 0 leads above threshold.")
        return

    records = [build_record(lead) for lead in qualifying]

    if args.export_csv:
        run_export(records, SF_EXPORT_DIR)
        return

    if args.dry_run or not has_credentials():
        run_dry(records)
        return

    sf = get_salesforce_client()
    run_live(records, sf)


if __name__ == "__main__":
    main()

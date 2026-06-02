# ---------------------------------------------------------------------------
# config.py — All constants for the lead generation pipeline.
# No logic lives here — only values that main.py and the agentic loop reference.
# To change model, scoring thresholds, or tool behaviour: edit here, not main.py.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

MODEL = "claude-sonnet-4-6"

# ---------------------------------------------------------------------------
# Company normalisation
#
# CANONICAL suffix list used to strip legal entity suffixes before deduplication.
# CRITICAL: The system prompt in prompts/system.md must describe this exact list.
# If the two diverge, deduplication will silently miss name variations.
#
# Normalisation algorithm (applied in order):
#   1. Lowercase
#   2. Remove each token in NORMALISE_SUFFIXES wherever it appears as a whole word
#   3. Strip all punctuation
#   4. Collapse whitespace and trim
#
# Example: "Smith's Plumbing Ltd." -> "smiths plumbing"
# Example: "ABC Group (UK) Ltd"    -> "abc"
# Example: "Joe's Cafe"            -> "joes cafe"
# ---------------------------------------------------------------------------

NORMALISE_SUFFIXES = ["ltd", "limited", "llc", "inc", "group", "uk", "co"]

# ---------------------------------------------------------------------------
# Default run parameters (overridable via get_user_config())
# ---------------------------------------------------------------------------

DEFAULT_MIN_LEADS = 5
DEFAULT_MAX_LEADS = 20
DEFAULT_MIN_SCORE = 40

# ---------------------------------------------------------------------------
# Scoring tier thresholds
# ---------------------------------------------------------------------------

SCORE_HOT = 70   # total_score >= 70  -> hot
SCORE_WARM = 40  # total_score >= 40  -> warm  (also == DEFAULT_MIN_SCORE)
                 # total_score <  40  -> discard

# ---------------------------------------------------------------------------
# Salesforce output node (optional integration)
#
# These constants drive integrations/salesforce.py. The integration is DORMANT
# by default: with no Salesforce credentials in the environment it runs a
# dry-run (prints the records it would create) or exports import-ready CSVs.
# To activate a live sync, set SF_USERNAME / SF_PASSWORD / SF_SECURITY_TOKEN
# in your .env (see .env.example) and install simple-salesforce.
#
# Field-mapping reference (output CSV column -> Salesforce field):
#   company         -> Account.Name        (+ website -> Account.Website)
#   name            -> Contact.FirstName / Contact.LastName  (split on space)
#   role            -> Contact.Title
#   email / phone   -> Contact.Email / Contact.Phone
#   source_platform -> LeadSource (Contact + Opportunity)
#   total_score     -> Opportunity.<SF_LEAD_SCORE_FIELD>  (custom field)
# ---------------------------------------------------------------------------

# Only leads scoring at or above this threshold are pushed to Salesforce.
SF_SYNC_THRESHOLD = SCORE_HOT  # 70 — "scored above threshold"

# Opportunity defaults.
SF_OPPORTUNITY_STAGE = "Prospecting"  # any valid Opportunity StageName in your org
SF_CLOSE_DATE_DAYS = 30               # Opportunity.CloseDate = today + N days

# Custom field on Opportunity that stores the lead's ICP score.
# You must create this field in Salesforce (Setup -> Object Manager ->
# Opportunity -> Fields & Relationships -> New -> Number). API name shown below.
SF_LEAD_SCORE_FIELD = "Lead_Score__c"

# Follow-up Task created for each synced lead.
SF_TASK_SUBJECT = "Follow up: {company}"  # {company} is substituted per lead
SF_TASK_DUE_DAYS = 3                       # Task.ActivityDate = today + N days

# Salesforce login domain: "login" for production, "test" for a sandbox.
# Overridden by the SF_DOMAIN environment variable if set.
SF_DOMAIN = "login"

# Where --export-csv writes Salesforce Data Loader-ready files.
SF_EXPORT_DIR = "output/salesforce"

# ---------------------------------------------------------------------------
# File paths
# ---------------------------------------------------------------------------

OUTPUT_DIR = "output"
DATA_DIR = "data"
SCRAPED_LOG_PATH = "data/scraped_log.csv"
SCRAPED_LOG_HEADERS = "date_added,email,company_normalised,status\n"
SYSTEM_PROMPT_PATH = "prompts/system.md"

# ---------------------------------------------------------------------------
# Tool definitions
#
# Three tools are passed into every API call:
#   1. web_search  — Anthropic native tool; no input_schema required
#   2. read_file   — custom; lets the model read any file by relative path
#   3. write_file  — custom; lets the model write or append to any file
#
# Tool execution is handled in main.py::execute_tool().
# ---------------------------------------------------------------------------

TOOLS = [
    # Native Anthropic web search — passes search queries to Bing/web automatically.
    {
        "type": "web_search_20250305",
        "name": "web_search",
    },

    # Custom read_file — model uses this to load scraped_log.csv or any other file.
    {
        "name": "read_file",
        "description": (
            "Read the full contents of a file. "
            "Use this to load scraped_log.csv at the start of each run."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path to the file, e.g. data/scraped_log.csv",
                }
            },
            "required": ["path"],
        },
    },

    # Custom write_file — model uses this to write the output CSV and append to the log.
    {
        "name": "write_file",
        "description": (
            "Write content to a file. "
            "Use append=true to add rows to scraped_log.csv without overwriting it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path to the file",
                },
                "content": {
                    "type": "string",
                    "description": "The full text content to write",
                },
                "append": {
                    "type": "boolean",
                    "description": "If true, append to the file instead of overwriting. Default false.",
                },
            },
            "required": ["path", "content"],
        },
    },
]

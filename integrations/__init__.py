"""Optional output integrations for the lead generation pipeline.

Each module here is a self-contained "output node" that consumes the lead CSVs
written by the pipeline (see prompts/system.md Step 6) and pushes qualifying
leads into an external system. Integrations are dormant by default — they run a
dry-run or CSV export unless the user supplies their own credentials.
"""

# PAN CAT (Collection and Automation Tool)

**Version:** v1.0

PAN CAT is a FastAPI and Playwright-based automation tool for UI-driven Palo Alto Networks firewall audits. It provides both a Web UI and a CLI with shared backend services for device management, target discovery, and repeatable screenshot collection.

---

## Key Features

- **Web UI & CLI Parity:** Manage devices, target groups, and audit runs from either the browser interface or the command line.
- **Interactive Discovery:** Launch an authenticated Playwright browser session, inspect DOM elements with frame scoping, validate locator uniqueness, and record optional navigation steps.
- **Reusable Target Groups:** Save curated target groups (`config/target_groups/`) with primary/fallback locators and reference thumbnails.
- **Automated Collection Jobs:** Execute audit runs against one or more devices and store timestamped screenshots and JSON manifests under `artifacts/runs/`.
- **Encrypted Credential Storage:** Local credentials and keys are stored under `config/credentials/` and excluded from release packages.

---

## Project Structure

```text
pan-cat/
├── backend/              # FastAPI app, services, models, Playwright engine & adapters
├── cli/                  # Typer-based CLI commands
├── frontend/             # Web UI (Devices, Discovery, Targets, Collection Jobs)
├── config/
│   ├── application.json  # App configuration
│   ├── profiles/         # Browser/device profiles
│   ├── credentials/      # Local encrypted credentials (empty in repo)
│   └── target_groups/    # Saved target group definitions (empty in repo)
├── tests/                # Unit and integration tests
├── artifacts/            # Run screenshots and manifests (empty in repo)
├── jobs/                 # Queued/tracked job state (empty in repo)
├── logs/                 # Application logs (empty in repo)
└── temp/                 # Temporary working files (empty in repo)

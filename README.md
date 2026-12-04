# University partner outreach

An [Agent Skills](https://agentskills.io/) package for researching a company, finding people who may partner with a university organization, validating employment and email patterns, and writing a CSV.

Works with Cursor, Claude Code, Codex, and other tools that load `SKILL.md` skills.

## What it does

1. Asks for the **university org profile** (website, file, or description) if unknown — and, in that same ask, confirms the **row-count target** (default 100+) — then targets technical / non-technical / field-specific roles to that niche.
2. Clarifies the outreach motion (campus/talent, partnerships, commercial intro, speakers).
3. Infers **company size** so cold seniority is appropriate (startup C-suite can be fine; hyperscale SVPs are not).
4. Defaults to **USA-based** contacts; opens other countries only if the US pool is exhausted.
5. Discovers the company’s email pattern from **evidence only** — never assumes `first.last`, `flast`, `first_last`, etc.
6. **Requires a corporate email on every row** — verified or pattern-derived; drops people without one; company fail-fast when no pattern locks and zero verified emails exist.
7. Verifies people **currently** work at the target company before keeping them.
8. Keeps researching until the user’s **row count** is met with accurate, email-verified records (no padding, no guessed inboxes, no blank Email cells).
9. Writes: `First Name, Last Name, Title, Company Name, Email`.

## Install

### Option A — paste this into any coding agent

Copy the block below into Claude Code, Codex, Cursor, or similar. Tell it where you want the skill (personal vs this project) if you care; otherwise it picks a sensible default for the tool it’s running in.

```text
Install the university-partner-outreach agent skills from
https://github.com/0ffffff/university-partner-outreach

1. Clone or sparse-checkout that repo (or download the skills/ folder).
2. Detect which tool you are (Claude Code, Cursor, Codex, Copilot, OpenCode, or other).
3. Copy both skill folders into the correct skills directory for this tool:
   - skills/university-partner-outreach/ (per-company research)
   - skills/university-partner-outreach-campaign/ (batch orchestration + registry)
   Destination examples:
   - Claude Code personal: ~/.claude/skills/university-partner-outreach/ and ~/.claude/skills/university-partner-outreach-campaign/
   - Claude Code project:  .claude/skills/university-partner-outreach/ and .claude/skills/university-partner-outreach-campaign/
   - Cursor personal:      ~/.cursor/skills/university-partner-outreach/ and ~/.cursor/skills/university-partner-outreach-campaign/
   - Cursor project:       .cursor/skills/ or .agents/skills/ (same two folder names)
   - Codex user:           ~/.agents/skills/ or ~/.codex/skills/
   - Codex repo:           .agents/skills/
   - Copilot personal:     ~/.copilot/skills/
   - Copilot project:      .github/skills/
   - OpenCode:             ~/.agents/skills/ or .agents/skills/ (also ~/.config/opencode/skills/)
   Prefer personal install unless I say this is for one repo only.
4. Confirm both install paths exist and each contains SKILL.md. Tell me the paths and how to invoke each skill.
5. Do not modify the skill contents unless I ask.
```

More detail (manual paths, repo layout): [INSTALL.md](INSTALL.md).

### Option B — use this repo as the project

Clone and open this folder in your coding agent. Canonical skill files live at:

```text
skills/university-partner-outreach/          # per-company research
skills/university-partner-outreach-campaign/  # batch orchestration + registry
```

This repo exposes both folders via symlinks under `.agents/skills/`, `.claude/skills/`, and `.cursor/skills/` so Cursor, Claude Code, and Codex can auto-discover them.

### Option C — manual copy

```bash
git clone https://github.com/0ffffff/university-partner-outreach.git
# pick one destination for your tool, e.g. Claude Code personal:
cp -R university-partner-outreach/skills/university-partner-outreach ~/.claude/skills/university-partner-outreach
cp -R university-partner-outreach/skills/university-partner-outreach-campaign ~/.claude/skills/university-partner-outreach-campaign
```

Restart or start a new agent chat if the skill does not appear immediately.

## Usage

Ask the agent something like:

> Research Acme for 100+ USA-based people who could partner with our university org. Write a CSV with First Name, Last Name, Title, Company Name, Email.

If you have not described the org yet, the agent should ask for a website, file, or short description first (e.g. SWE club vs strategy consulting), then chase matching roles (TPMs/eng directors vs marketing/PMs, etc.).

Point at a sample CSV if you have a preferred shape. The agent should follow `SKILL.md` and the linked reference files.

### Batch / campaign mode

For multiple companies, use the **campaign skill** (`skills/university-partner-outreach-campaign/`). Ask something like:

> Find 15 Bay Area fintech companies and generate outreach CSVs for our consulting club — 100 contacts per company.

The campaign agent will:

1. Ask for your university org profile if missing (and confirm row target per company).
2. Discover or accept a company list.
3. Skip companies already researched for this org (stored in `outreach-registry/`).
4. Fan out one coding-agent run per company via `orchestrate-outreach.sh` using a configurable runner.
5. Return a folder like `outreach-final-csvs-<timestamp>/` with one slugified CSV per company (e.g. `Back Market` → `back_market.csv`; the `Company Name` column inside the CSV still uses the display name).

Manual orchestration (when you already have a company list):

```bash
./scripts/orchestrate-outreach.sh \
  --org "ORG PROFILE TEXT OR https://org.example" \
  --org-id my-org \
  --rows 100 \
  --jobs 3 \
  Company1 Company2
```

On an interactive TTY the orchestrator opens a **progress TUI** (`progress.py watch`) while headless agents run. Use `--no-tui` for plain logs, or watch from another pane:

```bash
python3 skills/university-partner-outreach/scripts/progress.py watch outreach-runs/<run_id>
python3 skills/university-partner-outreach/scripts/progress.py demo mid-run
```

Final CSVs land in `outreach-final-csvs-<timestamp>/` as `{slug}.csv` (lowercase, underscores). Working partials during research use `{slug}.partial.csv` in the workspace root. Live run state lives in `outreach-runs/<run_id>/` (gitignored). Past runs are tracked in `outreach-registry/` (gitignored), including `entities.json` for canonical company/org IDs. Pass `--org-id` / `OUTREACH_ORG_ID` so registry dedupe survives org-profile rewording (text-hash `org_key` is only a fallback).

Runner selection (platform agnostic):

- Auto-detect: `agent` (Cursor), then `claude`, then `codex`
- Override with `OUTREACH_RUNNER=cursor-agent|claude-code|codex-cli|custom`
- For `custom`, provide `OUTREACH_RUN_CMD` with placeholders `{prompt_file}`, `{workspace}`, `{model}`

Example custom runner template:

```bash
OUTREACH_RUNNER=custom \
OUTREACH_RUN_CMD='my-agent-cli run --cwd {workspace} --model {model} < {prompt_file}' \
./scripts/orchestrate-outreach.sh --org "..." --org-id my-org Company1
```

Dry run (no agents launched):

```bash
./scripts/orchestrate-outreach.sh --org "..." --org-id my-org --dry-run Company1 Company2
```

## Layout

```text
skills/university-partner-outreach/
  SKILL.md                 # Per-company research workflow
  references/
    niche-roles.md         # Org niche → titles (load matching rows only)
    sources.md             # Where to look; trust tiers
    email-accuracy.md      # Pattern discovery + SMTP spotcheck
    examples.md            # Fictional shape / archetype examples
  scripts/
    progress.py / progress_lib.py  # Run-state + TUI watch (gh run watch style)
    track.py               # Telemetry once (not part of progress UI)
    harvest_company_site.py
    harvest_serp_batch.py  # Capped SERP (OUTREACH_SERP_*)
    filter_candidates.py
    email_*.py / apply_emails.py
skills/university-partner-outreach-campaign/
  SKILL.md                 # Campaign coordinator (discover, dedupe, orchestrate)
  scripts/
    orchestrate-outreach.sh
    company_registry.py    # Past runs per (company, org); --org-id / OUTREACH_ORG_ID
    resolve_entity.py      # Canonical company/org entity IDs
    entity_store.py
.agents/skills/…           # Symlink → skills/…
.claude/skills/…           # Symlink → skills/…
.cursor/skills/…           # Symlink → skills/…
examples/
  sample-outreach-schema.csv
scripts/
  orchestrate-outreach.sh  # Wrapper → campaign skill script
  validate_outreach_csv.py # Repo-level CSV validator
  measure_pipeline_smoke.py
```

Optional nicer TUI rendering: `pip install rich` (falls back to a stdlib alt-screen redraw if Rich is missing).

## Deterministic scripts (token hygiene)

Prefer these over open-ended agent search loops:

```bash
# People harvest
python3 skills/university-partner-outreach/scripts/harvest_company_site.py \
  --domain stripe.com --company Stripe -o candidates.jsonl
python3 skills/university-partner-outreach/scripts/filter_candidates.py \
  --in candidates.jsonl --title-pack "Partner,Alliance,University,Campus" --usa-only -o filtered.jsonl
python3 skills/university-partner-outreach/scripts/harvest_serp_batch.py \
  --company Stripe --domain stripe.com --max-queries 30 -o serp.jsonl   # needs OUTREACH_SERP_API_KEY

# Email
python3 skills/university-partner-outreach/scripts/email_mx.py --domain stripe.com
python3 skills/university-partner-outreach/scripts/email_verify.py spotcheck \
  --domain stripe.com --pattern first.last --csv keepers.csv
python3 skills/university-partner-outreach/scripts/apply_emails.py \
  --in keepers.csv --domain stripe.com --pattern first.last -o Stripe.partial.csv

# Campaign entities
python3 skills/university-partner-outreach-campaign/scripts/resolve_entity.py \
  company --name Stripe --domain stripe.com
```

Env knobs: `OUTREACH_SMTP_ENABLED`, `OUTREACH_SERP_PROVIDER` / `OUTREACH_SERP_API_KEY`, optional `OUTREACH_PEOPLE_API_*` (documented for future), `OUTREACH_REGISTRY_PATH`, `OUTREACH_ENTITIES_PATH`.

## Validate a CSV

```bash
python3 scripts/validate_outreach_csv.py path/to/outreach.csv
```

Checks required headers, non-empty fields, basic email shape, and duplicate name/email rows. It does **not** prove mailboxes exist.

## Privacy

Example names and addresses in the skill docs are fictional. Do not commit real outreach lists with personal data to this repo unless you intend to; keep generated CSVs local or gitignored.

## License

MIT — see [LICENSE](LICENSE).

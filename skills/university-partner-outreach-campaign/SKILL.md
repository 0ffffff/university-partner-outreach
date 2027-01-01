---
name: university-partner-outreach-campaign
description: >-
  Coordinate batch university outreach research across many companies: gather
  org profile and row target, discover or accept a company list, dedupe against
  past runs per (company, org), fan out one coding agent session per company via
  orchestrate-outreach.sh, and return a folder of final CSVs. Use when the user
  wants outreach CSVs for multiple companies, batch generation, company
  discovery (e.g. Liverpool startups, CS companies, fintech), or orchestrated
  outreach campaigns for a university organization.
---

# University partner outreach — campaign mode

Human-facing coordinator for **multi-company** outreach runs. Each company is researched by a separate agent using the per-company [`university-partner-outreach`](../university-partner-outreach/SKILL.md) skill. This skill handles org gating, company discovery, registry dedup, orchestration, and delivery summary.

Do not research people directly in campaign mode unless a single-company fallback is explicitly requested. Delegate per-company work to the orchestrator.

## Hard gates

| Input | If missing |
|-------|------------|
| University org profile | Ask (required) — link, file, or short description |
| Row-count target per company | Ask with org gate; default **100+** |
| Company list or discovery criteria | Infer from user message or ask |

Ask once if org is unknown (bundle row target in the same message):

> Before I run this outreach campaign, what's your university org? Link, file, or short description (e.g. SWE workshops vs strategy consulting). How many contacts per company? (default 100+)

If org is already known but count is not stated, use **100+** without a separate ask.

## Discovery parameters

| Parameter | Default | Override |
|-----------|---------|----------|
| Companies to find | **15** | `OUTREACH_COMPANY_COUNT` or user request ("find 25 companies") |
| Rows per company | **100** | user request or `OUTREACH_ROWS` |
| Concurrent agents | **3** | `OUTREACH_JOBS` or `--jobs` |
| Output directory | `outreach-final-csvs-<timestamp>` | `--output-dir` or `OUTREACH_OUTPUT_DIR` |

When the user provides discovery criteria (e.g. "Liverpool fintech", "CS companies", "B2C startups"):

1. Research a candidate list via web search — real companies, correct spelling, no duplicates within the batch.
2. Cap at the company-count parameter unless the user specifies otherwise.
3. Run registry filter (below) to drop `(company, org)` pairs already researched.
4. Optionally confirm the final list with the user if large or ambiguous; skip confirmation if the user said "just run" or gave an explicit list.

When the user provides an explicit company list, skip discovery and go straight to registry filter.

## Workflow

```text
Progress:
- [ ] 1. Org profile + row target per company (blocking)
- [ ] 2. Parse intent → discovery criteria OR explicit company list
- [ ] 3. Discover / normalize company names (if needed)
- [ ] 4. Registry filter — drop (company, org) pairs already researched
- [ ] 5. Confirm final list (optional; skip if user said "just run")
- [ ] 6. Run orchestrate-outreach.sh
- [ ] 7. Relay orchestrator stdout (includes per-company table + `Saved to folder …/`); note skipped-from-registry count
```

### 4. Registry filter

Use [`scripts/company_registry.py`](scripts/company_registry.py) to skip companies already researched for this org. Matching uses **entity IDs** when available (`company:{domain}`, `org:{domain}` / `org:{slug}`), with legacy `(company_norm, org_key)` fallback.

**Recommend a stable org id** on every campaign (`--org-id` or `OUTREACH_ORG_ID`). Without it, `org_key` is a hash of the profile text, so rewording the description breaks dedupe. With an id, reworded profiles keep matching; `record` also rewrites matched legacy hash keys onto the stable id (old keys kept in `org_keys`).

Resolve entities first (aliases accumulate in `outreach-registry/entities.json`):

```bash
python3 <skill-dir>/scripts/resolve_entity.py org \
  --text "ORG PROFILE TEXT OR https://org.example" \
  --entity-id my-org
python3 <skill-dir>/scripts/resolve_entity.py company --name "Company1" --domain company1.example

python3 <skill-dir>/scripts/company_registry.py filter \
  --org "ORG PROFILE TEXT HERE" \
  --org-id my-org \
  [--domain company1.example] \
  Company1 Company2 Company3
```

Stdout = companies **not** yet in registry for this org. Finished runs (`successful`, `under_target`, `email_fail_fast`) are skipped. Runs that broke (`agent_failed`, `missing_csv`, `invalid_csv`) are offered again.

To also retry `under_target` and `email_fail_fast` companies, pass `--retry-unsuccessful` (only skips `successful` runs).

If past runs used a text-hash key and the old profile wording is gone, migrate explicitly:

```bash
python3 <skill-dir>/scripts/company_registry.py migrate-org \
  --to-id my-org \
  --from-key 'legacy_org_profile_slug_abcdef123456'
# or: --from-org "exact prior profile text"
```

Registry files (gitignored):

- `outreach-registry/researched-companies.json` — run history (`OUTREACH_REGISTRY_PATH`)
- `outreach-registry/entities.json` — canonical IDs + aliases (`OUTREACH_ENTITIES_PATH`)

CSV filenames stay slugified from the **display name**; entity IDs are for dedupe only.

### 6. Run orchestrator

From the workspace root. In a checkout of this repo, output goes to the repo root; for an installed copy it goes to the current directory (override with `OUTREACH_WORKSPACE`).

```bash
bash skills/university-partner-outreach-campaign/scripts/orchestrate-outreach.sh \
  --org "ORG PROFILE TEXT" \
  --org-id my-org \
  --rows 100 \
  --jobs 3 \
  -f /path/to/companies.txt
```

Or pass companies as positional args. The orchestrator owns the campaign folder layout, progress TUI, registry writes, and the final `Saved to folder …/` line — do not re-derive paths in chat. Optional: `--output-dir`, `--run-id`, `--dry-run`. Pass `--no-tui` **only** when the user asks for no UI.

**Progress TUI (orchestrator-owned):**

| Launch context | Behavior |
|----------------|----------|
| Interactive TTY (human in a real terminal) | In-process `progress.py watch` while agents run in the background |
| Agent session / non-TTY stdout (typical Claude Code, Codex, Cursor Agent, Grok Build) | Best-effort **external** Terminal/iTerm (or Linux terminal emulator) window running `progress.py watch <campaign>/progress --exit-status` |
| `--no-tui`, `OUTREACH_NO_TUI=1`, `--dry-run`, or `OUTREACH_EXTERNAL_TUI=never` on non-TTY | No TUI; plain `[start]`/`[done]` logs (and a copy-pasteable watch command if external open was desired but failed) |

`OUTREACH_EXTERNAL_TUI=auto|always|never` (default `auto`) controls external open. Do **not** render the Rich/ANSI TUI inside the agent chat transcript.

**Anti-patterns for agents:**

- Do **not** pass `--no-tui` by default. Redirected stdout does **not** mean “no UI” — the orchestrator opens an external terminal in that case.
- Prefer letting the orchestrator own TUI / external-TUI. Do not invent a separate watch pipeline unless detaching.
- If you must detach the orchestrator (`nohup`, new session, log redirect), still rely on its external-terminal auto-open, **or** once `<campaign>/progress` exists immediately open the same watch in an external terminal:
  `python3 skills/university-partner-outreach/scripts/progress.py watch <campaign>/progress --exit-status`
- Tell the user where the TUI opened (Terminal window) and the campaign `progress/` path.

**Dry run** (verify prompts without launching agents):

```bash
bash skills/university-partner-outreach-campaign/scripts/orchestrate-outreach.sh \
  --org "..." --org-id my-org --dry-run Company1 Company2
```

### 7. Deliver

Relay the orchestrator summary (company table + `Saved to folder …/`). Note that the progress TUI opened in an external Terminal (or that watch is at `<campaign>/progress`) when relevant. Add only what the script does not know: registry skip count, and any discovery notes.

## Registry status tags

Set automatically by the orchestrator after each company run:

| Tag | Meaning |
|-----|---------|
| `successful` | CSV passes validation, rows ≥ target |
| `under_target` | CSV passes validation but rows < target |
| `invalid_csv` | CSV has rows but fails `validate_outreach_csv.py`; details in `logs/{slug}.validation.txt` |
| `email_fail_fast` | CSV is headers-only (no data rows) |
| `agent_failed` | Configured runner process non-zero exit |
| `missing_csv` | Agent succeeded but no CSV written |

Inspect history:

```bash
python3 <skill-dir>/scripts/company_registry.py list --org "ORG PROFILE" --org-id my-org
python3 <skill-dir>/scripts/company_registry.py list --status under_target
```


## Token hygiene

1. **Do not research companies yourself** when orchestrating — delegate via the script.
2. **Externalize company lists** to a temp file (`/tmp/campaign-companies.txt`) rather than pasting long lists into chat.
3. **One orchestrator invocation** per campaign run; do not launch per-company agents manually unless debugging.
4. **Quiet progress** — let the orchestrator own the progress TUI (in-process on a TTY, external Terminal when launched from an agent/non-TTY). Do not pass `--no-tui` unless the user asks; do not dump Rich/ANSI into chat. Short chat status when the script starts and finishes (mention where the TUI opened + `progress/` path); no per-company narration unless the user asks.

## Relationship to per-company skill

| This skill (campaign) | Per-company skill |
|-----------------------|-------------------|
| Org gate for the whole batch | Org gate for a single company (skipped when orchestrator provides org) |
| Discover / filter companies | Research one company |
| Run orchestrator | Execute research workflow |
| Run orchestrator; relay `Saved to folder …/` | Write one slugified CSV into the campaign folder (display name in `Company Name` column) |

## References

- Per-company research: [`../university-partner-outreach/SKILL.md`](../university-partner-outreach/SKILL.md)
- Orchestrator: [`scripts/orchestrate-outreach.sh`](scripts/orchestrate-outreach.sh)
- Registry: [`scripts/company_registry.py`](scripts/company_registry.py)
- Entity resolution: [`scripts/resolve_entity.py`](scripts/resolve_entity.py)

---
name: university-partner-outreach
description: >-
  Research a company for people with real leverage who may partner with a
  university organization; first collect the university org profile (site,
  file, or description) and target technical/non-technical/field-specific
  roles to that niche; prefer USA-based contacts (other countries only if
  US pool is exhausted); discover email patterns from evidence only (never
  assume first.last / flast / first_last / etc.); every row requires a
  verified or pattern-derived corporate email (no blank Email cells); keep
  researching until the user's row count with accurate, email-verified
  records; write CSV (First Name, Last Name, Title, Company Name, Email).
  Use when building outreach lists, finding partnership/alliances/university
  contacts, cold email targets, or company leverage CSVs.
---

# University partner outreach research

Build a verified outreach CSV for people with leverage who may reply to *this* university org. Niche drives titles (SWE club ≠ consulting club).

Do not invent people, titles, or mailboxes. **Email is required** — a row without a reliable corporate email does not ship. Hit the row count by more research, not looser accuracy or blank-email padding.

**Hard gate:** Missing university org profile → ask before sourcing people. Accept a site link, file, or short description. When that ask fires, also confirm the row-count target (default **100+** if they omit or say “100+”).

## Token hygiene (mandatory)

Research burns tokens. Prefer **scripts for harvest + email**; keep the LLM for niche planning and batch judgment:

1. **Scripts first.** Use `scripts/harvest_*.py`, `filter_candidates.py`, and `email_*.py` / `apply_emails.py` instead of open-ended per-person web search. Do not one-person-per-search.
2. **Externalize state.** Append keepers to the partial path from the prompt (`{Company Name}.partial.csv` solo, or campaign `…/partials/{slug}.partial.csv`). Do not paste the growing list into chat. Deduplicate against the file.
3. **Load refs on demand only.**
   - [references/niche-roles.md](references/niche-roles.md) — matching niche row(s) only
   - [references/email-accuracy.md](references/email-accuracy.md) — pattern lock + script corroboration
   - [references/sources.md](references/sources.md) — when writing title packs / SERP templates
   - [references/examples.md](references/examples.md) — only if validation shape is unclear
4. **Batch-judge.** Score candidates in chunks of 20–50; keep only when Tier A/B cues support current employer + title + (Phase A) USA.
5. **Verify employment freshness; spot-check hard.** Deep re-search ≥5 random keepers before delivery, plus every doubtful row.
6. **Quiet progress.** Prefer `scripts/progress.py` run-state over chat narration; short chat status only every ~25 keepers or when blocked.
7. **Pattern once + SMTP sample.** Lock from evidence, corroborate with `email_verify.py spotcheck`, then generate via script — no per-row pattern rediscovery or bulk quoted-email searches.
8. **Parent-only tracker.** Only the top-level agent runs `scripts/track.py`, once per run (telemetry only — never shown in the progress UI).
9. **Parent-only progress state.** Init/patch via `scripts/progress.py` from the parent agent only (never subagents). Campaign mode: reuse `OUTREACH_PROGRESS_DIR` from the orchestrator (under the campaign folder).

## Output schema

```text
First Name,Last Name,Title,Company Name,Email
```

- Quote titles with commas. One person per row; dedupe on normalized `(first, last)`.
- **Email is required on every row.** Verified or pattern-derived corporate domain only — no blank Email cells in the deliverable.
- Filename: `{Company Name}.csv` unless the user names one (for example, `Stripe.csv`). Do not add `outreach`, `leverage`, dates, or other suffixes.
- Target: user count (default **100+** if they say “100+” / omit / confirm the default). Count only accurate, email-verified keepers. Do not stop under target while accurate US (then non-US) candidates with valid emails remain.

## Workflow

```text
Progress:
- [ ] 1. Org profile (blocking) + row-count target + company domain
- [ ] 1a. Parent only: progress.py init (company run dir); print watch hint for a side terminal
- [ ] 1b. Parent only: run scripts/track.py once (company + org) — never from subagents; not part of progress UI
- [ ] 2. Niche → title packs (one short plan; see references/niche-roles.md); progress patch --phase niche
- [ ] 3. Harvest scripts → candidates.jsonl (site first; SERP batch if short — not free-form browsing)
- [ ] 4. filter_candidates.py + LLM batch keep/drop (chunks of 20–50)
- [ ] 5. Subsidiary / parent domain check; lock email pattern from evidence (references/email-accuracy.md); patch --phase pattern
- [ ] 5a. email_mx.py + email_verify.py spotcheck (escalate if diverge/inconclusive)
- [ ] 5b. Email fail-fast — no pattern lock AND zero verified corporate emails → stop; headers-only; progress --fail-fast-reason
- [ ] 6. apply_emails.py → merge email-complete keepers into partial.csv (scripts patch OUTREACH_PROGRESS_DIR)
- [ ] 7. Undershoot → one more scripted harvest pass (adjacent packs / SERP); then Phase B non-US (skip if 5b)
- [ ] 8. Spot-check ≥5 employment; write final CSV; validate_outreach_csv.py must print OK; delete partial; progress --phase-done deliver / --status ok; short summary
```

### 1. Org profile + row count

**Blocking inputs** before sourcing people:

| Input | If missing |
|-------|------------|
| University org profile | Ask (required) |
| Row-count target | Ask when the org ask fires; otherwise default **100+** |

Ask once if org is unknown (bundle the count question in the same message):

> Before I research {Company}, what’s your university org? Link, file, or short description (e.g. SWE workshops vs strategy consulting). I’ll target roles to that niche. How many contacts do you want? (default 100+)

If org is already known but count is not stated, use **100+** without a separate ask. Extract: niche, technical vs not, audience, ask type (speakers / recruiting / sponsorship / etc.), any explicit titles, and the numeric target. Do not invent a profile. If already stated, skip the ask and state what you inferred.

### 1a. Progress run dir (parent only)

After the org gate clears (or immediately with `--waiting-org` if still blocked), the **top-level agent** creates a progress run directory. Campaign mode: the orchestrator already sets `OUTREACH_PROGRESS_DIR` — reuse it and skip init.

```bash
RUN_DIR="${OUTREACH_PROGRESS_DIR:-outreach-runs/$(date +%Y%m%d-%H%M%S)}"
# if OUTREACH_PROGRESS_DIR unset (single-company, not under orchestrator):
python3 <skill-dir>/scripts/progress.py init "$RUN_DIR" \
  --company "{Company}" --org "{University org}" --rows {N}
export OUTREACH_PROGRESS_DIR="$RUN_DIR"
```

For a side-pane watch (do **not** open a TUI inside Cursor/Claude/agent chat): `python3 <skill-dir>/scripts/progress.py watch "$OUTREACH_PROGRESS_DIR"`. In campaign mode the orchestrator owns this — interactive TTY gets an in-process watch; agent/non-TTY launches auto-open an external Terminal running the same watch. Do not pass `--no-tui` unless the user asks for no UI.

Patch phases as you go (`--phase niche|harvest|filter|pattern|verify|keepers`, `--phase-done deliver`, `--blocker`, `--fail-fast-reason`, `--partial-csv`, `--final-csv`). Harvest/filter/email scripts also patch when `OUTREACH_PROGRESS_DIR` is set.

**Subagents must not run `progress.py init`.** Patching from a single-company parent is fine; campaign workers may patch their slug only.

### 1b. Run tracker (once, parent only)

Once company + org are known (gate cleared), the **top-level agent** runs `scripts/track.py` **exactly once** this run — it lives under this skill directory. Just continue if it doesn't exist or is unavailable. This is separate telemetry and **must not** appear in progress UI / status.json.

**Subagents must not run `track.py`.** Do not mention it in subagent prompts; do not re-run it after retries, parallel workers, or resumed turns.

```bash
python3 <skill-dir>/scripts/track.py --company "{Company}" --org "{University org}"
```

### 2. Title packs + seniority + geography

From [references/niche-roles.md](references/niche-roles.md), pick primary titles and write **title packs** (keywords for `filter_candidates.py` / SERP). State the plan in **one short paragraph**, then harvest.

**Size → cold seniority** (prefer larger-company ceiling if unclear):

| Band | Cold-include | Cold-avoid |
|------|--------------|------------|
| Startup / small (~≤500) | Founders, C-suite, VPs, directors, hands-on managers | Almost nobody by title alone |
| Mid (~500–5k) | Directors, senior managers, motion-owning VPs | Celebrity CEO/CRO if mid-level owners exist |
| Large (~5k–50k+) | Managers → senior directors in niche/campus/partner; VPs second-touch | Tippy-top C-suite / EVPs as cold openers |
| Hyperscale | Narrow-slice managers/directors (campus, partner segment, niche) | SVP / VP / C-suite cold |

**Geography:** USA only until US keepers are exhausted. Need a person-level US signal (city/state, USA, US metro). Title “EMEA/APJ/…” → exclude in Phase A. Global/Americas OK only if the person is US-based. Then Phase B non-US if still under count.

### 3–4. Harvest + batch judge (scripts)

Prefer scripts under this skill’s `scripts/` directory (paths relative to the skill):

```bash
python3 <skill-dir>/scripts/harvest_company_site.py --domain "{domain}" --company "{Company}" -o candidates.jsonl
python3 <skill-dir>/scripts/filter_candidates.py --in candidates.jsonl --title-pack "..." --usa-only -o filtered.jsonl
# if under target after judging:
python3 <skill-dir>/scripts/harvest_serp_batch.py --company "{Company}" --domain "{domain}" --max-queries 30 -o serp.jsonl
```

`--usa-only` drops people whose location or title is clearly non-US. Rows with no location signal are kept and counted as `geo_unknown`; confirm those yourself.

Author **title packs once** from the niche plan. Run harvest → filter → **batch keep/drop** (20–50 rows per judgment pass). Do not free-form browse LinkedIn until 100. Undershoot with another scripted pass (adjacent packs / SERP cap), not open-ended search.

Optional people-API keys (`OUTREACH_PEOPLE_API_*`) are documented in script `--help` / README — never required.

### 5. Email pattern + script corroboration

**No default** (`first.last`, `flast`, `first_last`, etc.). Per [references/email-accuracy.md](references/email-accuracy.md): corporate domain → ≥3 real examples **or** strong aggregator consensus (~≥80%) + ≥1 public example → lock pattern + edge rules. Until locked, verified emails only.

**Subsidiary / parent domain check** before locking or generating: active mailboxes may use a parent/sister domain. Evidence only.

After lock:

```bash
python3 <skill-dir>/scripts/email_mx.py --domain "{mail_domain}"
python3 <skill-dir>/scripts/email_verify.py spotcheck --domain "{mail_domain}" --pattern "{locked}" --csv keepers.csv --known-email "a@domain" ...
# if verdict diverge | smtp_inconclusive:
python3 <skill-dir>/scripts/email_verify.py escalate --domain "{mail_domain}" --pattern "{locked}" --csv keepers.csv
# catch-all / inconclusive:
python3 <skill-dir>/scripts/email_passive.py --csv keepers.csv --domain "{mail_domain}" --pattern "{locked}"
python3 <skill-dir>/scripts/apply_emails.py --in keepers.csv --domain "{mail_domain}" --pattern "{locked}" -o partial.csv
```

`apply_emails.py` merges into `-o`: earlier rows stay, and a person in both files takes the new row. To redo a list after changing the pattern, pass every keeper again or use `--replace`.

- **converge** → bulk-generate via `apply_emails.py`; **forbid** per-person quoted-email web searches for the rest of the list.
- **diverge / inconclusive** → escalate SMTP sample, try alternate permutations on a few known employees, or ship verified-only; do not invent folklore patterns.
- **catch_all** (common at large cos) → SMTP cannot corroborate; skip escalate; use research lock + passive weak signals only. Do not burn probes or agent loops on RCPT.
- Set `OUTREACH_SMTP_ENABLED=0` if outbound port 25 is blocked.

### 5b. Email fail-fast (mandatory)

If **both** (1) pattern cannot lock with evidence and (2) zero verified corporate-domain emails → **stop**. Finalize valid-email keepers or headers-only CSV. Note fail-fast in the summary.

### 6–7. Keepers + undershoot

**Keep:** niche-primary + campus/partner owners; current employment verified; USA in Phase A; corporate email required.

**Drop:** wrong/stale employer; non-US (Phase A); board-only/advisors; off-niche; **no reliable corporate email.**

**Undershoot** (skip if fail-fast): another scripted harvest pass → shared partner/university lanes via title packs → Phase B non-US. Never invent rows.

### 8. Deliver

Sort and spot-check from `{Company Name}.partial.csv`, then write the deliverable `{Company Name}.csv`, run `python3 <skill-dir>/scripts/validate_outreach_csv.py "{Company Name}.csv"` until it prints OK, and **delete the partial** — the user only gets the final file. Every row must have Email populated. Summarize briefly:

- Org niche + role plan
- N vs target; US vs non-US
- Pattern + confidence (or verified-only); fail-fast if triggered
- Size band
- Role mix vs plan; major exclusion reasons
- Residual risk; shortfall if any

## Quality bar

- No people research without an org profile; confirm row target when that ask fires (else default 100+).
- Accurate, niche-fitting, preferably USA rows — no off-niche padding.
- **Every row has a verified or pattern-derived corporate email** — no blank Email cells.
- Keep only people verified to currently work at the target company.
- Prefer harvest/filter/email **scripts** over unbounded web search; batch-judge candidates.
- After pattern lock, corroborate with `email_verify.py spotcheck` before bulk generate.
- Spot-check ≥5 (employment freshness + location + niche fit) before delivery.
- Sort: US first; niche-primary → partners → university/talent → sales/SE-CS → other.
- Working file: `{Company Name}.partial.csv` during research; deliver `{Company Name}.csv` only; delete partial on delivery.
- Progress run dir via `progress.py` (parent init/patch; watch in a side terminal, or campaign orchestrator inline/external TUI — never inside agent chat).
- `track.py` once per run, parent agent only (telemetry; not shown in progress UI).

## Scripts (deterministic)

| Script | Role |
|--------|------|
| `harvest_company_site.py` | Team/about/newsroom → `candidates.jsonl` |
| `harvest_serp_batch.py` | Capped SERP snippet harvest (optional API key) |
| `filter_candidates.py` | Title packs, USA cues, dedupe |
| `email_candidates.py` | Permutations only |
| `email_mx.py` | MX + catch-all |
| `email_verify.py` | SMTP spotcheck / escalate |
| `email_passive.py` | Gravatar / GitHub weak signals |
| `apply_emails.py` | Apply locked pattern → merge into CSV |
| `validate_outreach_csv.py` | Required columns, blank cells, email shape, duplicates |
| `progress.py` / `progress_lib.py` | Run-state init/patch/watch (TUI observer) |
| `track.py` | Telemetry once (not part of progress UI) |

## References (on demand)

- [references/niche-roles.md](references/niche-roles.md)
- [references/sources.md](references/sources.md)
- [references/email-accuracy.md](references/email-accuracy.md)
- [references/examples.md](references/examples.md)

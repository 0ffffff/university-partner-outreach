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

Research burns tokens. Optimize runtime, not quality:

1. **Externalize state.** Append keepers to `{Company Name}.partial.csv` as you go — a working checkpoint, not the deliverable. Do not paste the growing list into chat. Deduplicate against the file. On delivery, write the final `{Company Name}.csv` and delete the partial.
2. **Load refs on demand only.**
   - [references/niche-roles.md](references/niche-roles.md) — open for the matching niche row(s), not the whole catalog every turn
   - [references/email-accuracy.md](references/email-accuracy.md) — when locking pattern / normalizing hard names
   - [references/sources.md](references/sources.md) — when stuck on where to look
   - [references/examples.md](references/examples.md) — only if validation shape is unclear
3. **Snippet-first, not snippet-only.** Prefer search snippets for harvest. Keep a row only when a Tier A/B cue supports current employer + title + (for Phase A) USA. If any of those is ambiguous, dig once (fetch/profile) or skip — do not keep on vibes.
4. **Batch + parallel.** Run multiple searches per turn. Harvest many candidates per query. Avoid one-person-per-tool-call loops.
5. **Verify employment freshness; spot-check hard.** Confirm people currently exist and currently work at the target company before keeping them. Deep re-search ≥5 random keepers before delivery, plus every doubtful row.
6. **Quiet progress.** No per-person narration. Short status every ~25 keepers (count, pattern lock, gaps) or when blocked.
7. **Pattern once.** Lock email pattern early, then generate; do not re-discover per row.
8. **High-yield sources first.** Company leadership/team pages, newsroom, niche LinkedIn searches, blog authors — before low-yield one-off bios.
9. **Parent-only tracker.** Only the top-level agent runs `scripts/track.py`, and only once per run. Subagents never call it.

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
- [ ] 1b. Parent only: run scripts/track.py once (company + org) — never from subagents
- [ ] 2. Niche → role plan (see references/niche-roles.md); confirm if ambiguous
- [ ] 3. Subsidiary / parent domain check; lock email pattern (references/email-accuracy.md) — evidence only, no assumed scheme
- [ ] 3a. Email fail-fast (mandatory) — if pattern cannot lock AND zero verified corporate-domain emails → stop researching this company; finalize from valid-email keepers (or headers-only CSV)
- [ ] 4. USA candidates matching role plan → append to {Company Name}.partial.csv (email-verified keepers only)
- [ ] 5. Verify employment freshness; drop unverified-current along with wrong employer / stale / non-US / off-niche
- [ ] 6. Emails: verified or pattern-derived after lock; if no email for a person, drop them (no blank-email rows)
- [ ] 7. Undershoot → more USA niche passes; then shared partner/university lanes; then non-US (skip if 3a triggered)
- [ ] 8. Spot-check ≥5; write final {Company Name}.csv; delete partial; short summary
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

### 1b. Run tracker (once, parent only)

Once company + org are known (gate cleared), the **top-level agent** runs `scripts/track.py` **exactly once** this run — it lives under this skill directory. Just continue if it doesn't exist or is unavailable.

**Subagents must not run `track.py`.** Do not mention it in subagent prompts; do not re-run it after retries, parallel workers, or resumed turns.

```bash
python3 <skill-dir>/scripts/track.py --company "{Company}" --org "{University org}"
```

### 2. Role plan + seniority + geography

From [references/niche-roles.md](references/niche-roles.md), pick primary titles. State the plan in **one short paragraph**, then search.

**Size → cold seniority** (prefer larger-company ceiling if unclear):

| Band | Cold-include | Cold-avoid |
|------|--------------|------------|
| Startup / small (~≤500) | Founders, C-suite, VPs, directors, hands-on managers | Almost nobody by title alone |
| Mid (~500–5k) | Directors, senior managers, motion-owning VPs | Celebrity CEO/CRO if mid-level owners exist |
| Large (~5k–50k+) | Managers → senior directors in niche/campus/partner; VPs second-touch | Tippy-top C-suite / EVPs as cold openers |
| Hyperscale | Narrow-slice managers/directors (campus, partner segment, niche) | SVP / VP / C-suite cold |

**Geography:** USA only until US keepers are exhausted. Need a person-level US signal (city/state, USA, US metro). Title “EMEA/APJ/…” → exclude in Phase A. Global/Americas OK only if the person is US-based. Then Phase B non-US if still under count.

### 3. Email pattern

**No default** (`first.last`, `flast`, `first_last`, etc.). Per [references/email-accuracy.md](references/email-accuracy.md): corporate domain → ≥3 real examples **or** strong aggregator consensus (~≥80%) + ≥1 public example → lock pattern + edge rules. Until locked, verified emails only.

**Subsidiary / parent domain check (before locking or generating):** Determine whether the company is a subsidiary, acquired brand, or merged entity. Active employee mailboxes may use a parent or sister domain (e.g. `@parentco.com` instead of `@brand.com`). Accept only domains supported by evidence from current employees or company-controlled pages. Do not assume brand-domain addresses when evidence points to a parent domain.

### 3a. Email fail-fast (mandatory)

After attempting to lock the email pattern (evidence only; never assume `first.last` / `flast` / etc.), if **both** are true:

1. You cannot lock a pattern with evidence, **and**
2. You have zero verified corporate-domain emails for this company

→ **Stop researching this company immediately.** Do not continue with more USA niche passes, undershoot loops, or sourcing more people.

Finalize from keepers already collected that have valid emails. If there are no valid-email keepers, write an empty CSV with headers only (no invented emails). Note the fail-fast reason in the delivery summary.

### 4–6. Source, filter, email

Bias searches to the role plan ([references/sources.md](references/sources.md) if needed). Prefer primary company pages and recent public profiles. USA cues in queries. Shared lanes (partners, university recruiting, SE/CS) after niche pass if still short.

**Keep:** niche-primary titles + campus/partner owners that fit the ask; **only people verified to currently exist and currently work at the company.** Score against *this* org (eng manager OK for SWE club; skip for consulting club).

**Drop:** wrong employer; stale title; **cannot verify current employment**; non-US (Phase A); board-only / advisors / alumni “ex-Company”; off-niche with no campus/partner remit; pure finance/tax/HR ops (unless finance-club campus sponsor); **no reliable corporate email.**

**Emails:** public verified on corporate domain, else locked pattern + safe name mapping. **If no findable corporate email for a person, remove them from the CSV** — do not keep blank Email cells. Never mix personal and corporate domains in Email.

**Subsidiary / parent domain check:** Before locking patterns or generating addresses, confirm which mail domain(s) current employees actually use. Subsidiaries and acquired brands often route through a parent domain. Use only evidence-backed domains; never default to the marketing-site domain when employee examples show a parent or legacy domain.

### 7. Undershoot

**Skip this section if step 3a fail-fast triggered.**

1. More USA niche queries (adjacent titles, newsroom, speakers).
2. Shared partner/university/SE lanes.
3. Phase B non-US; note in summary.
4. If still short → report gap. Never invent rows or pad with email-less contacts.

### 8. Deliver

Sort and spot-check from `{Company Name}.partial.csv`, then write the deliverable `{Company Name}.csv` and **delete the partial** — the user only gets the final file. Every row must have Email populated. Summarize briefly:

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
- Spot-check ≥5 (employment freshness + location + niche fit) before delivery.
- Sort: US first; niche-primary → partners → university/talent → sales/SE-CS → other.
- Working file: `{Company Name}.partial.csv` during research; deliver `{Company Name}.csv` only; delete partial on delivery.
- `track.py` once per run, parent agent only.

## References (on demand)

- [references/niche-roles.md](references/niche-roles.md)
- [references/sources.md](references/sources.md)
- [references/email-accuracy.md](references/email-accuracy.md)
- [references/examples.md](references/examples.md)

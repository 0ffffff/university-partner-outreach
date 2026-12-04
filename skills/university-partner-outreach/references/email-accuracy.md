# Email accuracy

Open when locking a company pattern or normalizing hard names. Lock once, then generate — do not re-run discovery per row.

Bad addresses waste the list and burn sender reputation. There is **no overall default** email scheme — not `first.last`, not `flast` / first-initial+lastname, not `firstlast`, not `first`, not `first_last`, not `last.first`, not anything else — until evidence for *this company* locks one.

**Pattern discovery and name normalization are mandatory** before any bulk generation. **Never fabricate a mailbox.** If you cannot verify or pattern-derive a corporate email for a person, **drop them from the CSV** — do not ship blank Email cells. Hitting the user’s row count means finding more real people with real/locked-pattern addresses, not guessing inboxes or padding with email-less rows.

## Goal

For every Email cell, either:

1. **Verified**: address seen in a trustworthy public source for that person, or
2. **Pattern-safe**: generated from a **locked company pattern** with high confidence and unambiguous name mapping.

If neither applies, **remove the person from the CSV** and keep researching others. Do not invent an address. Do not keep the row with a blank Email.

## Company-level fail-fast

After attempting pattern lock with evidence, if **both**:

1. You cannot lock a pattern with evidence, **and**
2. You have zero verified corporate-domain emails for this company

→ **Stop researching this company.** Finalize from keepers that already have valid emails. If none exist, deliver headers-only CSV. Do not continue sourcing people or running undershoot loops.

## Step A — Domain and subsidiary / parent check

1. **Subsidiary / parent domain check (mandatory):** Before locking patterns or generating addresses, determine whether the company is a subsidiary, acquired brand, or merged entity. Active employee mailboxes may use a parent or sister domain (e.g. `@parentco.com` instead of `@brand.com`).
2. Confirm the corporate mail domain from **evidence** — usually the company’s primary website domain, sometimes a parent domain or variant like `company.com` vs `company.co.uk`.
3. Accept only domains supported by evidence from **current** employees or company-controlled pages. Do not assume brand-domain addresses when examples point to a parent domain.
4. Reject `@gmail.com` / personal domains for the Email column unless the user explicitly wants personal outreach.

## Step B — Discover the prevailing pattern

Do this even if the user suggests a pattern; user hints are hypotheses to test.

### Evidence to collect (stack until confident)

| Evidence | Weight |
|----------|--------|
| Multiple public pages showing `someone@domain` for current employees | High |
| Email-format aggregator pages showing one dominant % | Medium-high (corroborate with ≥1 real example) |
| Press releases, support docs, Git commits, research papers listing company emails | High |
| Single contact-info scrape or one random directory hit | Low alone |
| “Everyone uses first.last” folklore with zero examples | None |

### Candidate patterns (reference only — never a prior)

These are labels for what you might *observe*. None is preferred a priori:

| Pattern | Example |
|---------|---------|
| `first.last` | `jane.doe@acme.com` |
| `flast` | `jdoe@acme.com` |
| `firstl` | `janed@acme.com` |
| `firstlast` | `janedoe@acme.com` |
| `first` | `jane@acme.com` (collision-prone) |
| `first_last` | `jane_doe@acme.com` |
| `last.first` | `doe.jane@acme.com` |

If two patterns appear in the wild, do not “pick the SaaS-typical one.” Collect more examples until one dominates, or stick to per-person verified addresses only.

### Lock criteria

| Confidence | Requirement | Bulk generate? |
|------------|-------------|----------------|
| **High** | ≥3 real employee addresses on the same pattern, **or** aggregator ≥~80% on one pattern **plus** ≥1 corroborating public address | Yes |
| **Medium** | Aggregator consensus without public examples, **or** only 1–2 public examples | Yes only with explicit user accept of risk; flag in delivery notes |
| **Low** | Conflicting patterns, zero examples, or only industry folklore | **No** — trigger company fail-fast if also zero verified emails; otherwise ship only per-person verified emails (drop rows without email)

Record the locked pattern in your working notes and the final summary. If nothing locks, say so explicitly and apply fail-fast when appropriate.

## Step C — Name → local-part normalization

Apply rules consistently. Document company-specific exceptions when public examples show them.

| Name situation | Default rule | Verify with examples when possible |
|----------------|--------------|-------------------------------------|
| Simple `Jane Doe` | Apply **only** the locked pattern (e.g. `jane.doe` *if* locked to `first.last`) | No lock → no generated local-part; drop row unless verified |
| Hyphenated last (`Fitz-Gerald`) | keep hyphen: `jane.fitz-gerald` | Some strip hyphens — only strip if examples show it |
| Multiple first names / preferred name | Use the name they use professionally publicly | Don’t expand nicknames (`Joe`↛`joseph`) unless verified |
| Particles (`van Ryn`, `de Vries`) | Often concatenated or first particle only — **needs examples** | e.g. `alex.vanryn` vs `alex.van.ryn` |
| Accents (`Ortuño`) | Usually ASCII-fold: `ortuno` | Match public examples |
| Apostrophes (`O'Keefe`) | Often removed: `okeefe` | Confirm |
| Initials / suffixes (`Jr`, `III`) | Omit suffixes | — |
| Very long / compound surnames | Prefer verified address; else drop row | Do not truncate randomly |

**Collision rule:** If two people would generate the same address, do not emit both as patterned emails; find verified addresses or drop the ambiguous one.

## Step D — Corroborate pattern (scripts), then generate

After locking a pattern from evidence (Step B), **do not** burn tokens on per-person `"quoted email"` web searches for the whole list. Use scripts:

1. **`email_mx.py --domain {domain}`** — MX present? Catch-all?
2. **`email_verify.py spotcheck --domain … --pattern {locked} --csv keepers.csv --known-email …`** — SMTP sample (default ~8) of patterned addresses **plus** publicly verified examples.
   - **converge** → bulk-generate with `apply_emails.py` / locked pattern.
   - **diverge** or **smtp_inconclusive** → `email_verify.py escalate` on a few known employees (try alternate permutations). Keep options open; do not silently invent folklore.
   - **catch_all** → SMTP accepts prove nothing; use `email_passive.py` (Gravatar / optional GitHub) as weak positives only; still prefer research-locked pattern + verified examples.
3. Passive checks still valid: exact-string search for a **small sample**, consistency with locked pattern, employment freshness.
4. Do **not** claim “mailbox exists” unless a verifier returned accept on a non-catch-all domain. Label internally as `verified` vs `pattern_high`.
5. Disable SMTP with `OUTREACH_SMTP_ENABLED=0` when port 25 is blocked; treat as inconclusive and rely on research lock + verified emails.

### Confidence labels (internal; optional column only if user asks)

| Label | Meaning |
|-------|---------|
| `verified` | Public listing or authoritative doc for that person |
| `pattern_high` | Locked high-confidence pattern + clean name mapping (+ SMTP converge when available) |
| `pattern_medium` | Medium pattern confidence or awkward name |
| `unverified` | Should not appear in the CSV Email column — drop the row |

Default CSV includes only `verified` and `pattern_high` (and `pattern_medium` only with user risk accept).

## Step E — Overrides

Maintain a small override map while building:

```text
(first_lower, last_lower) -> email
```

Use when a public source shows a non-default local part (e.g. `alex.kim@` instead of `alex.kimlee@`). Overrides always beat generation.

## Anti-patterns

- Assuming any scheme up front (`first.last`, `flast`, `firstlast`, `first_last`, etc.) because “most companies do X”
- Treating a user-suggested pattern as fact without testing it against real addresses
- Copying emails from SEO spam pages that list every permutation
- Using `@company.io` when employees actually use `@company.com`
- Using a brand domain when current employees use a parent domain
- Generating emails for people whose employment you have not verified
- Homegrown “smart” guesses (`j.doe`, `jane.d`) without evidence that pattern exists at the company
- Keeping rows with blank Email cells instead of dropping the person
- Continuing to source people after company fail-fast (no pattern lock + zero verified corporate emails)
- Stopping under the row target because pattern research is hard — keep finding people with verified/pattern emails until fail-fast applies or the target is met

## Minimal research script (agent checklist)

```text
[ ] Subsidiary / parent domain checked; mail domain(s) evidence-backed
[ ] Domain confirmed
[ ] Zero prior on pattern (no assumed scheme)
[ ] ≥3 example addresses OR (aggregator dominant % + ≥1 example)
[ ] Pattern locked; conflicts resolved — OR verified-only / fail-fast
[ ] Normalization rules written for hyphens/particles (from examples)
[ ] email_mx.py + email_verify.py spotcheck (escalate if diverge/inconclusive)
[ ] apply_emails.py for bulk rows — no per-row quoted-email search loop
[ ] Drop any person without verified or pattern-derived email before delivery
```

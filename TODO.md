# TODO

Implemented (see `skills/*/scripts` and README): email permutations, MX/catch-all, SMTP spotcheck+escalate, passive Gravatar/GitHub, company-site + SERP harvest, filter/apply_emails, entity resolution.

Remaining ideas:

- Optional Apollo/PDL `harvest_people_api.py` behind `OUTREACH_PEOPLE_API_*`
- Stronger HTML extractors for JS-heavy team pages
- Full agent bakeoff with billed token metering when the runner exposes it

---

## Entity resolution for companies and orgs

**Status:** implemented (v1 + stable org ids)

Canonical IDs in `outreach-registry/entities.json` via `resolve_entity.py`. Registry `filter`/`record` match on `company_entity_id` + `org_entity_id` (legacy norm/key fallback). Prefer `--org-id` / `OUTREACH_ORG_ID` so dedupe does not depend on hashing org profile text; `migrate-org` rewrites legacy hash keys. CSV filenames remain slugified display names.

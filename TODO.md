# TODO

## Entity resolution for companies and orgs

**Status:** parked

Today `company_registry.py` dedupes on exact normalized strings only (`company_norm` + `org_key` from raw profile text). Aliases like "ABC Consulting" vs "A Big Consulting Group" (same firm) or two descriptions of the same university org are treated as separate entities → duplicate research runs.

**Goal:** Resolve companies and orgs to a canonical entity ID (evidence-backed), accumulate aliases, and use that for registry filter/record so behavior is consistent regardless of how the user names things.

**Proposed v1:**

- **Companies:** canonical key from primary website domain (e.g. `company:abcconsulting.com`); verify via website/LinkedIn; store `aliases[]`.
- **Orgs:** canonical key from org website domain or verified club URL (e.g. `org:cycberkeley.org`); store `aliases[]` for free-text profile variants.
- **Registry:** extend or add `outreach-registry/entities.json`; `filter` / `record` match on `entity_id`, not just display name.
- **Resolver:** campaign agent or `resolve_entity.py` helper — lookup aliases → if unknown, web-search for domain/URL → record mapping on first run.

**Keep unchanged:** slugified CSV filenames (`back_market.csv`) stay derived from display name or canonical slug; entity ID is for dedup only.

**Touches:** `company_registry.py`, campaign `SKILL.md`, possibly orchestrator post-run hook.

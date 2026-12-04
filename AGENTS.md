# Agent notes

When working in this repository, follow the appropriate skill:

| Task | Skill |
|------|-------|
| Research **one company** → CSV | [`skills/university-partner-outreach/SKILL.md`](skills/university-partner-outreach/SKILL.md) |
| **Batch / campaign** — discover companies, dedupe past runs, orchestrate many companies | [`skills/university-partner-outreach-campaign/SKILL.md`](skills/university-partner-outreach-campaign/SKILL.md) |

Both folders are linked from `.agents/skills/`, `.claude/skills/`, and `.cursor/skills/` for tool auto-discovery.

Per-company skill: read `references/` (`niche-roles.md`, `sources.md`, `email-accuracy.md`, `examples.md`) as needed; prefer `scripts/` harvest + email tools over open-ended search; `scripts/progress.py` for run-state / TUI watch; `scripts/track.py` for telemetry (not shown in the progress UI).

Campaign skill: `scripts/orchestrate-outreach.sh` (fan out agents), `scripts/company_registry.py` + `scripts/resolve_entity.py` (entity-aware dedupe).

Example people and emails in docs are fictional. Do not commit real outreach CSVs with personal data unless explicitly asked.

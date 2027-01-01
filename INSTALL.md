# Install

This package follows the [Agent Skills](https://agentskills.io/) format: a folder with `SKILL.md` plus supporting markdown. Same files work across tools; only the install path changes.

Canonical source in this repo:

```text
skills/university-partner-outreach/           # per-company research
skills/university-partner-outreach-campaign/  # batch orchestration + registry
```

## Paste into any coding agent

Use this when you want Claude Code, Codex, Cursor, or another agent to install the skills for you:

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

## Manual install by tool

| Tool | Personal (all projects) | Project (this repo only) |
|------|-------------------------|--------------------------|
| Claude Code | `~/.claude/skills/university-partner-outreach/` + `...-campaign/` | `.claude/skills/` (both folders) |
| Cursor | `~/.cursor/skills/` (both folders) | `.cursor/skills/` or `.agents/skills/` |
| Codex | `~/.agents/skills/` or `~/.codex/skills/` | `.agents/skills/` (both folders) |
| GitHub Copilot | `~/.copilot/skills/` | `.github/skills/` (both folders) |
| OpenCode | `~/.agents/skills/` or `~/.config/opencode/skills/` | `.agents/skills/` or `.opencode/skills/` |

Example (Claude Code, personal):

```bash
git clone https://github.com/0ffffff/university-partner-outreach.git
mkdir -p ~/.claude/skills
cp -R university-partner-outreach/skills/university-partner-outreach ~/.claude/skills/
cp -R university-partner-outreach/skills/university-partner-outreach-campaign ~/.claude/skills/
```

Example (Codex, user):

```bash
mkdir -p ~/.agents/skills
cp -R university-partner-outreach/skills/university-partner-outreach ~/.agents/skills/
cp -R university-partner-outreach/skills/university-partner-outreach-campaign ~/.agents/skills/
```

After copying, start a new agent session (or restart the tool) if the skills do not show up.

## Campaign runner config (cross-platform)

The campaign orchestrator is CLI-agnostic and supports multiple runners:

- `OUTREACH_RUNNER=auto` (default): tries `agent` / `cursor-agent`, then `grok`, `claude`, `codex`
- Explicit runner: `grok-build`, `cursor-agent`, `claude-code`, `codex-cli`
- Custom runner: `OUTREACH_RUNNER=custom` plus `OUTREACH_RUN_CMD`

`OUTREACH_RUN_CMD` must include these placeholders:

- `{prompt_file}` path to generated prompt text
- `{workspace}` workspace root
- `{model}` model id from `OUTREACH_MODEL`

Example:

```bash
OUTREACH_RUNNER=custom \
OUTREACH_RUN_CMD='my-agent-cli run --cwd {workspace} --model {model} < {prompt_file}' \
bash skills/university-partner-outreach-campaign/scripts/orchestrate-outreach.sh --org "..." Stripe
```

## Using this repo as the working directory

Open the cloned repo in your agent. Symlinks under `.agents/skills/`, `.claude/skills/`, and `.cursor/skills/` point at both folders under `skills/`, so discovery works without a separate copy step.

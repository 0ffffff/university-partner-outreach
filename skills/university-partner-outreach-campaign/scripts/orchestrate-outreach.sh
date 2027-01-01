#!/usr/bin/env bash
# Fan out independent AI coding agent sessions — one per company —
# each running the university-partner-outreach skill against a shared org profile.
set -euo pipefail

# Physical path, so launching through a .claude/.cursor/.agents symlink still
# finds the real skills folder.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SKILLS_DIR="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
SKILL_DIR="$SKILLS_DIR/university-partner-outreach"
SKILL_PATH="$SKILL_DIR/SKILL.md"
REGISTRY_SCRIPT="$SCRIPT_DIR/company_registry.py"
PROGRESS_SCRIPT="$SKILL_DIR/scripts/progress.py"
VALIDATE_SCRIPT="$SKILL_DIR/scripts/validate_outreach_csv.py"
# Workspace = where outputs and the registry live. In a checkout of this repo
# that is the repo root; for an installed copy it is the caller's directory.
if [[ -n "${OUTREACH_WORKSPACE:-}" ]]; then
  REPO_ROOT="$(cd "$OUTREACH_WORKSPACE" && pwd -P)"
elif [[ -f "$SKILLS_DIR/../scripts/orchestrate-outreach.sh" ]]; then
  REPO_ROOT="$(cd "$SKILLS_DIR/.." && pwd -P)"
else
  REPO_ROOT="$(pwd -P)"
fi
export OUTREACH_REGISTRY_PATH="${OUTREACH_REGISTRY_PATH:-$REPO_ROOT/outreach-registry/researched-companies.json}"
export OUTREACH_ENTITIES_PATH="${OUTREACH_ENTITIES_PATH:-$REPO_ROOT/outreach-registry/entities.json}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DEFAULT_OUTPUT_DIR="$REPO_ROOT/outreach-final-csvs-$STAMP"
RUN_ID="$STAMP"
RUN_ID_SET=0

ORG_TEXT=""
ORG_FILE=""
ORG_ID="${OUTREACH_ORG_ID:-}"
COMPANIES_FILE=""
JOBS="${OUTREACH_JOBS:-3}"
ROWS="${OUTREACH_ROWS:-100}"
DRY_RUN=0
SKIP_REGISTRY=0
NO_TUI=0
if [[ "${OUTREACH_NO_TUI:-0}" == "1" ]]; then
  NO_TUI=1
fi
EXTERNAL_TUI="${OUTREACH_EXTERNAL_TUI:-auto}" # auto|always|never
TUI_MODE=off # off|inline|external
MODEL="${OUTREACH_MODEL:-auto}"
OUTPUT_DIR="${OUTREACH_OUTPUT_DIR:-$DEFAULT_OUTPUT_DIR}"
RUNNER="${OUTREACH_RUNNER:-auto}"
CUSTOM_RUN_CMD="${OUTREACH_RUN_CMD:-}"
CAMPAIGN_DIR=""
LOG_DIR=""
PROGRESS_DIR=""
PARTIAL_DIR=""
OUTPUT_DIR_REL=""
PARTIAL_DIR_REL=""

usage() {
  cat <<'EOF'
Usage:
  orchestrate-outreach.sh --org "..." Company1 Company2 ...
  orchestrate-outreach.sh --org-file org-profile.md -f companies.txt
  echo -e "Company1\nCompany2" | orchestrate-outreach.sh --org "..." --org-id my-org

Fan out one agent CLI process per company. Each agent runs the
university-partner-outreach skill against the same university org profile
and writes final CSVs into a dedicated output directory.

Required (one of):
  --org TEXT           Shared university org profile (link, description, etc.)
  --org-file PATH      Read org profile from a file

Companies (one or more sources):
  positional args      Company names
  -f, --file PATH      One company per line (# comments and blanks skipped)
  stdin                Same as --file when stdin is not a TTY

Options:
  -j, --jobs N         Max concurrent agents (default: 3, or OUTREACH_JOBS)
  --rows N             Target row count per company (default: 100, or OUTREACH_ROWS)
  --run-id ID          Campaign run id for registry (default: campaign folder basename)
  --org-id SLUG        Stable org id for registry dedupe (or OUTREACH_ORG_ID)
  --output-dir PATH    Campaign folder (default: ./outreach-final-csvs-<timestamp>)
                       Holds final CSVs plus progress/, logs/, partials/
  --skip-registry      Do not record results in company_registry.py
  --dry-run            Print prompts / commands only; do not launch agents
  --no-tui             Do not auto-start progress watch (plain [start]/[done] logs)
  -h, --help           Show this help

Env:
  OUTREACH_JOBS        Default concurrency
  OUTREACH_ROWS        Default row target
  OUTREACH_MODEL       Model id (default: auto). Example: auto, composer-2.5
  OUTREACH_OUTPUT_DIR  Default campaign folder
  OUTREACH_RUNNER      Runner adapter: auto|grok-build|cursor-agent|claude-code|codex-cli|custom
  OUTREACH_RUN_CMD     Required when OUTREACH_RUNNER=custom. Command template with:
                       {prompt_file} {workspace} {model}
  OUTREACH_WORKSPACE   Folder for outputs + registry (default: this repo when run from
                       a checkout, else the current directory)
  OUTREACH_ORG_ID      Stable org slug for registry (recommended; avoids text-hash drift)
  OUTREACH_REGISTRY_PATH  Registry JSON path (default: outreach-registry/researched-companies.json)
  OUTREACH_PROGRESS_DIR   Set by this script to <campaign>/progress for agents/scripts
  OUTREACH_NO_TUI      Set to 1 to disable progress TUI / external watch (same as --no-tui)
  OUTREACH_EXTERNAL_TUI   auto (default): open an external terminal watch when stdout
                       is not a TTY; always: always open external; never: never open
                       external (interactive TTY still gets in-process watch)
  OUTREACH_TERMINAL    Optional macOS override: terminal|iterm (default: follow TERM_PROGRAM)
EOF
}

die() {
  echo "error: $*" >&2
  exit 1
}

shell_escape() {
  printf "'%s'" "${1//\'/\'\\\'\'}"
}

slugify() {
  local s
  s="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed -E 's/[^a-z0-9]+/_/g; s/^_+//; s/_+$//; s/_+/_/g')"
  if [[ -z "$s" ]]; then
    s="company"
  fi
  printf '%s' "$s"
}

build_prompt() {
  local company="$1"
  local slug="$2"
  local org="$3"
  local rows="$4"
  local final_csv_rel="$5"
  local partial_csv_rel="$6"
  local resume_note=""
  if [[ -f "$REPO_ROOT/${partial_csv_rel}" ]]; then
    resume_note=$(cat <<EOF

Resume: "${partial_csv_rel}" already exists. Deduplicate against it, keep accurate rows, and continue researching until you hit ${rows}+ email-verified rows in the final "${final_csv_rel}". Do not start from scratch unless the partial is unusable.
EOF
)
  elif [[ -f "$REPO_ROOT/${final_csv_rel}" ]]; then
    resume_note=$(cat <<EOF

Resume: "${final_csv_rel}" exists but is under target or incomplete. Deduplicate against it, continue researching, and rewrite the final CSV at ${rows}+ accurate email-verified rows.
EOF
)
  elif [[ -f "$REPO_ROOT/${slug}.partial.csv" ]]; then
    resume_note=$(cat <<EOF

Resume: legacy "${slug}.partial.csv" exists in workspace root. Deduplicate against it, continue researching, and write keepers to "${partial_csv_rel}" / final "${final_csv_rel}".
EOF
)
  elif [[ -f "$REPO_ROOT/${company}.partial.csv" ]]; then
    resume_note=$(cat <<EOF

Resume: legacy "${company}.partial.csv" exists in workspace root. Deduplicate against it, continue researching, and write the final CSV to "${final_csv_rel}".
EOF
)
  elif [[ -f "$REPO_ROOT/${company}.csv" ]]; then
    resume_note=$(cat <<EOF

Resume: legacy "${company}.csv" exists in workspace root. Deduplicate against it, continue researching, and write the updated final CSV to "${final_csv_rel}".
EOF
)
  fi
  cat <<EOF
Follow the university-partner-outreach skill in this workspace (${SKILL_PATH}). Read and obey that SKILL.md before researching.

University org profile (already provided — do NOT ask for it again; use this for niche/role targeting):
---
${org}
---

Company to research: ${company}
Row target: ${rows}+ accurate, email-verified rows (do not stop under target while accurate US, then non-US, candidates with valid emails remain).
${resume_note}
Requirements:
- Tailor titles and keepers to THIS university org's niche, not a generic list.
- Prefer USA contacts first; other countries only if the US pool is exhausted.
- Discover email patterns from evidence only (never assume first.last / flast / first_last / etc.).
- Check subsidiary/parent mail domains before locking patterns or generating addresses.
- Every row must have a verified or pattern-derived corporate email (no blank Email cells).
- Verify people currently work at the company before keeping them; drop stale or unverified employment.
- If email fail-fast triggers (no pattern lock + zero verified corporate emails), deliver headers-only CSV and stop researching this company.
- Externalize state: append email-verified keepers to "${partial_csv_rel}" as you go; dedupe against the file.
- Final deliverable: write "${final_csv_rel}" with columns:
  First Name,Last Name,Title,Company Name,Email
- Use "${company}" in the Company Name column (display name), not the slugified filename.
- Skill scripts live in ${SKILL_DIR}/scripts/. Run them as: python3 ${SKILL_DIR}/scripts/<name>.py …
- Other agents share this workspace. Put every working file (candidates, keepers, overrides, …) in "${PARTIAL_DIR_REL}/" with the prefix "${slug}.".
- Before finishing, run validate_outreach_csv.py on "${final_csv_rel}" and fix what it reports. A CSV that fails validation is recorded as invalid, whatever its row count.
- Leave "${partial_csv_rel}" in place; the orchestrator deletes it once the final CSV passes (this replaces the skill's delete step).
- Progress: patch via python3 ${PROGRESS_SCRIPT} patch "${PROGRESS_DIR}" --slug ${slug} --phase … (and --partial-csv / --final-csv). Other scripts report progress automatically.
- Run python3 ${SKILL_DIR}/scripts/track.py once after org+company are known (continue if unavailable).
- Quiet progress; short summary at the end. Do not invent people, titles, or emails.
EOF
}

# Cursor's CLI installs as `agent` / `cursor-agent`. Once switched to the Grok
# Build channel, the same names run Grok Build, which has different flags.
AGENT_BIN=""
find_agent_bin() {
  local name
  for name in agent cursor-agent; do
    if command -v "$name" >/dev/null 2>&1; then
      AGENT_BIN="$name"
      return 0
    fi
  done
  return 1
}

is_grok_build() {
  "$1" --version </dev/null 2>/dev/null | grep -qi '^grok'
}

# Sets RUNNER and AGENT_BIN.
detect_runner() {
  case "$RUNNER" in
    auto)
      if find_agent_bin; then
        RUNNER="cursor-agent"
      elif command -v grok >/dev/null 2>&1; then
        RUNNER="grok-build"
      elif command -v claude >/dev/null 2>&1; then
        RUNNER="claude-code"
      elif command -v codex >/dev/null 2>&1; then
        RUNNER="codex-cli"
      else
        die "no supported runner found. Install agent/grok/claude/codex or set OUTREACH_RUNNER=custom with OUTREACH_RUN_CMD"
      fi
      ;;
    cursor-agent) find_agent_bin || true ;;
  esac
  if [[ "$RUNNER" == "cursor-agent" && -n "$AGENT_BIN" ]] && is_grok_build "$AGENT_BIN"; then
    RUNNER="grok-build"
  fi
  if [[ "$RUNNER" == "grok-build" ]]; then
    if command -v grok >/dev/null 2>&1; then
      AGENT_BIN="grok"
    elif find_agent_bin && ! is_grok_build "$AGENT_BIN"; then
      AGENT_BIN=""
    fi
  fi
}

# Agents start with the workspace as their current directory (see run_one).
build_command_str() {
  local runner="$1"
  local prompt_file="$2"
  local workspace="$3"
  local model="$4"
  # "auto" is a Cursor model name; elsewhere it means "use the CLI's default".
  local model_args=""
  if [[ -n "$model" && "$model" != "auto" ]]; then
    model_args=" --model $(shell_escape "$model")"
  fi
  case "$runner" in
    cursor-agent)
      printf '%s -p --force --trust --workspace %s --model %s < %s' \
        "${AGENT_BIN:-agent}" \
        "$(shell_escape "$workspace")" \
        "$(shell_escape "$model")" \
        "$(shell_escape "$prompt_file")"
      ;;
    grok-build)
      printf '%s --always-approve --cwd %s%s --prompt-file %s' \
        "${AGENT_BIN:-grok}" \
        "$(shell_escape "$workspace")" \
        "$model_args" \
        "$(shell_escape "$prompt_file")"
      ;;
    claude-code)
      # Headless Claude denies anything not pre-approved. Allow research, the
      # skill's own scripts, and edits inside the campaign folder only.
      local tools="" tool
      for tool in Read Glob Grep WebSearch WebFetch \
        "Edit(/$CAMPAIGN_DIR/**)" \
        "Bash(python3 $SKILL_DIR/scripts/*)"; do
        tools+=" $(shell_escape "$tool")"
      done
      printf 'claude -p%s --allowedTools%s < %s' \
        "$model_args" \
        "$tools" \
        "$(shell_escape "$prompt_file")"
      ;;
    codex-cli)
      # workspace-write blocks network by default; the harvest scripts need it.
      printf 'codex exec --cd %s --sandbox workspace-write -c sandbox_workspace_write.network_access=true%s - < %s' \
        "$(shell_escape "$workspace")" \
        "$model_args" \
        "$(shell_escape "$prompt_file")"
      ;;
    custom)
      [[ -n "$CUSTOM_RUN_CMD" ]] || die "OUTREACH_RUN_CMD is required when OUTREACH_RUNNER=custom"
      local cmd="$CUSTOM_RUN_CMD"
      cmd="${cmd//\{prompt_file\}/$(shell_escape "$prompt_file")}"
      cmd="${cmd//\{workspace\}/$(shell_escape "$workspace")}"
      cmd="${cmd//\{model\}/$(shell_escape "$model")}"
      printf '%s' "$cmd"
      ;;
    *)
      die "unsupported OUTREACH_RUNNER: $runner"
      ;;
  esac
}

map_registry_status() {
  local status="$1"
  case "$status" in
    ok) printf '%s' "successful" ;;
    under-target) printf '%s' "under_target" ;;
    email-fail-fast) printf '%s' "email_fail_fast" ;;
    agent-failed) printf '%s' "agent_failed" ;;
    missing-csv) printf '%s' "missing_csv" ;;
    invalid-csv) printf '%s' "invalid_csv" ;;
    dry-run) printf '%s' "successful" ;;
    *) printf '%s' "agent_failed" ;;
  esac
}

record_registry() {
  local company="$1"
  local status="$2"
  local rows="$3"
  local csv_rel="$4"
  [[ "$SKIP_REGISTRY" -eq 1 ]] && return 0
  [[ "$DRY_RUN" -eq 1 ]] && return 0
  local registry_status
  registry_status="$(map_registry_status "$status")"
  local record_args=(
    --org "$ORG_TEXT"
    --company "$company"
    --run-id "$RUN_ID"
    --status "$registry_status"
    --rows "$rows"
    --csv "$csv_rel"
  )
  if [[ -n "$ORG_ID" ]]; then
    record_args+=(--org-id "$ORG_ID")
  fi
  python3 "$REGISTRY_SCRIPT" record "${record_args[@]}"
}

map_progress_status() {
  local status="$1"
  case "$status" in
    email-fail-fast) printf '%s' "fail-fast" ;;
    *) printf '%s' "$status" ;;
  esac
}

progress_init_campaign() {
  [[ -f "$PROGRESS_SCRIPT" ]] || return 0
  local args=(init "$PROGRESS_DIR" --campaign --org "$ORG_TEXT" --run-id "$RUN_ID" --rows "$ROWS" --jobs "$JOBS")
  if [[ -n "$ORG_ID" ]]; then
    args+=(--org-id "$ORG_ID")
  fi
  local company slug
  for company in "${COMPANIES[@]}"; do
    slug="$(slugify "$company")"
    args+=(--company "${company}=${slug}")
  done
  python3 "$PROGRESS_SCRIPT" "${args[@]}" >/dev/null
}

progress_company_running() {
  local slug="$1"
  local company="$2"
  local partial_csv="$3"
  [[ -f "$PROGRESS_SCRIPT" ]] || return 0
  [[ -n "$PROGRESS_DIR" ]] || return 0
  # Do not attach final_csv yet — avoids showing stale rows from a prior run.
  python3 "$PROGRESS_SCRIPT" patch "$PROGRESS_DIR" \
    --slug "$slug" \
    --company "$company" \
    --status running \
    --phase harvest \
    --partial-csv "$partial_csv" >/dev/null 2>&1 || true
}

progress_company_done() {
  local slug="$1"
  local company="$2"
  local status="$3"
  local rows="$4"
  local final_csv="$5"
  [[ -f "$PROGRESS_SCRIPT" ]] || return 0
  [[ -n "$PROGRESS_DIR" ]] || return 0
  local pstatus
  pstatus="$(map_progress_status "$status")"
  local args=(
    patch "$PROGRESS_DIR"
    --slug "$slug"
    --company "$company"
    --status "$pstatus"
    --rows "$rows"
    --final-csv "$final_csv"
  )
  if [[ "$pstatus" == "ok" || "$pstatus" == "under-target" || "$pstatus" == "dry-run" ]]; then
    args+=(--phase-done deliver)
  elif [[ "$pstatus" == "fail-fast" ]]; then
    args+=(--fail-fast-reason "email fail-fast or empty CSV" --phase pattern)
  elif [[ "$pstatus" == "agent-failed" || "$pstatus" == "missing-csv" || "$pstatus" == "invalid-csv" ]]; then
    args+=(--blocker "$pstatus" --phase-done harvest)
  fi
  python3 "$PROGRESS_SCRIPT" "${args[@]}" >/dev/null 2>&1 || true
}

progress_complete_run() {
  [[ -f "$PROGRESS_SCRIPT" ]] || return 0
  [[ -n "$PROGRESS_DIR" ]] || return 0
  python3 "$PROGRESS_SCRIPT" patch "$PROGRESS_DIR" --complete-run >/dev/null 2>&1 || true
}

applescript_escape() {
  # Escape for double-quoted AppleScript string literals.
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

watch_command() {
  printf 'python3 %s watch %s --exit-status' \
    "$(shell_escape "$PROGRESS_SCRIPT")" \
    "$(shell_escape "$PROGRESS_DIR")"
}

print_watch_hint() {
  echo "Watch progress: $(watch_command)"
}

open_external_progress_watch() {
  # Best-effort: open a real terminal window running progress.py watch.
  # Never abort the campaign if the UI cannot open.
  local cmd
  cmd="$(watch_command)"
  local os
  os="$(uname -s 2>/dev/null || echo unknown)"

  if [[ "$os" == "Darwin" ]]; then
    local app="Terminal"
    local prefer="${OUTREACH_TERMINAL:-}"
    if [[ -z "$prefer" ]]; then
      case "${TERM_PROGRAM:-}" in
        iTerm.app) prefer=iterm ;;
        Apple_Terminal) prefer=terminal ;;
      esac
    fi
    case "$prefer" in
      iterm|iTerm|iTerm.app)
        if [[ -d /Applications/iTerm.app || -d "$HOME/Applications/iTerm.app" ]]; then
          app="iTerm"
        fi
        ;;
    esac
    local as_cmd
    as_cmd="$(applescript_escape "$cmd")"
    if [[ "$app" == "iTerm" ]]; then
      osascript >/dev/null 2>&1 <<EOF
tell application "iTerm"
  activate
  if (count of windows) = 0 then
    create window with default profile
  else
    tell current window
      create tab with default profile
    end tell
  end if
  tell current session of current window
    write text "${as_cmd}"
  end tell
end tell
EOF
    else
      osascript >/dev/null 2>&1 <<EOF
tell application "Terminal"
  activate
  do script "${as_cmd}"
end tell
EOF
    fi
    return $?
  fi

  if command -v xdg-terminal-exec >/dev/null 2>&1; then
    xdg-terminal-exec bash -lc "$cmd" >/dev/null 2>&1 &
    return 0
  fi
  if command -v x-terminal-emulator >/dev/null 2>&1; then
    x-terminal-emulator -e bash -lc "$cmd" >/dev/null 2>&1 &
    return 0
  fi
  return 1
}

# --- parse args ---
POSITIONAL=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --org)
      [[ $# -ge 2 ]] || die "--org requires a value"
      ORG_TEXT="$2"
      shift 2
      ;;
    --org-file)
      [[ $# -ge 2 ]] || die "--org-file requires a path"
      ORG_FILE="$2"
      shift 2
      ;;
    --org-id)
      [[ $# -ge 2 ]] || die "--org-id requires a value"
      ORG_ID="$2"
      shift 2
      ;;
    -f|--file)
      [[ $# -ge 2 ]] || die "--file requires a path"
      COMPANIES_FILE="$2"
      shift 2
      ;;
    -j|--jobs)
      [[ $# -ge 2 ]] || die "--jobs requires a number"
      JOBS="$2"
      shift 2
      ;;
    --rows)
      [[ $# -ge 2 ]] || die "--rows requires a number"
      ROWS="$2"
      shift 2
      ;;
    --run-id)
      [[ $# -ge 2 ]] || die "--run-id requires a value"
      RUN_ID="$2"
      RUN_ID_SET=1
      shift 2
      ;;
    --output-dir)
      [[ $# -ge 2 ]] || die "--output-dir requires a path"
      OUTPUT_DIR="$2"
      shift 2
      ;;
    --skip-registry)
      SKIP_REGISTRY=1
      shift
      ;;
    --no-tui)
      NO_TUI=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --)
      shift
      POSITIONAL+=("$@")
      break
      ;;
    -*)
      die "unknown option: $1 (try --help)"
      ;;
    *)
      POSITIONAL+=("$1")
      shift
      ;;
  esac
done

# --- org profile ---
if [[ -n "$ORG_FILE" ]]; then
  [[ -f "$ORG_FILE" ]] || die "org file not found: $ORG_FILE"
  ORG_TEXT="$(cat "$ORG_FILE")"
fi
if [[ -z "${ORG_TEXT//[[:space:]]/}" ]]; then
  die "org profile required: pass --org TEXT or --org-file PATH"
fi

# --- validate numbers ---
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || die "--jobs must be a positive integer (got: $JOBS)"
[[ "$ROWS" =~ ^[1-9][0-9]*$ ]] || die "--rows must be a positive integer (got: $ROWS)"

# --- collect companies ---
COMPANIES=()
add_company_line() {
  local line="$1"
  line="${line#"${line%%[![:space:]]*}"}"
  line="${line%"${line##*[![:space:]]}"}"
  [[ -z "$line" ]] && return 0
  [[ "$line" == \#* ]] && return 0
  COMPANIES+=("$line")
}

for c in "${POSITIONAL[@]+"${POSITIONAL[@]}"}"; do
  add_company_line "$c"
done

if [[ -n "$COMPANIES_FILE" ]]; then
  [[ -f "$COMPANIES_FILE" ]] || die "companies file not found: $COMPANIES_FILE"
  while IFS= read -r line || [[ -n "$line" ]]; do
    add_company_line "$line"
  done <"$COMPANIES_FILE"
fi

if [[ ! -t 0 ]]; then
  while IFS= read -r line || [[ -n "$line" ]]; do
    add_company_line "$line"
  done
fi

if [[ ${#COMPANIES[@]} -gt 0 ]]; then
  SEEN_FILE="$(mktemp)"
  DEDUPED=()
  for c in "${COMPANIES[@]}"; do
    key="$(printf '%s' "$c" | tr '[:upper:]' '[:lower:]')"
    if grep -Fxq -- "$key" "$SEEN_FILE" 2>/dev/null; then
      continue
    fi
    printf '%s\n' "$key" >>"$SEEN_FILE"
    DEDUPED+=("$c")
  done
  COMPANIES=("${DEDUPED[@]}")
  rm -f "$SEEN_FILE"
fi

[[ ${#COMPANIES[@]} -gt 0 ]] || die "no companies given (args, --file, or stdin)"

detect_runner
if [[ "$DRY_RUN" -eq 0 ]]; then
  case "$RUNNER" in
    cursor-agent) [[ -n "$AGENT_BIN" ]] || die "'agent' CLI not found on PATH" ;;
    grok-build) [[ -n "$AGENT_BIN" ]] || die "'grok' CLI not found on PATH" ;;
    claude-code) command -v claude >/dev/null 2>&1 || die "'claude' CLI not found on PATH" ;;
    codex-cli) command -v codex >/dev/null 2>&1 || die "'codex' CLI not found on PATH" ;;
    custom) [[ -n "$CUSTOM_RUN_CMD" ]] || die "OUTREACH_RUN_CMD is required when OUTREACH_RUNNER=custom" ;;
    *) die "unsupported OUTREACH_RUNNER: $RUNNER" ;;
  esac
fi

# Resolve campaign folder (workspace-relative paths OK).
if [[ "$OUTPUT_DIR" != /* ]]; then
  OUTPUT_DIR="$REPO_ROOT/$OUTPUT_DIR"
fi
mkdir -p "$OUTPUT_DIR"
CAMPAIGN_DIR="$(cd "$OUTPUT_DIR" && pwd)"
OUTPUT_DIR="$CAMPAIGN_DIR"

case "$CAMPAIGN_DIR" in
  "$REPO_ROOT"/*) OUTPUT_DIR_REL="${CAMPAIGN_DIR#"$REPO_ROOT/"}" ;;
  "$REPO_ROOT") OUTPUT_DIR_REL="." ;;
  *) die "--output-dir must be inside workspace: $REPO_ROOT" ;;
esac

if [[ "$RUN_ID_SET" -eq 0 ]]; then
  RUN_ID="$(basename "$CAMPAIGN_DIR")"
fi

LOG_DIR="$CAMPAIGN_DIR/logs"
PROGRESS_DIR="$CAMPAIGN_DIR/progress"
PARTIAL_DIR="$CAMPAIGN_DIR/partials"
if [[ "$OUTPUT_DIR_REL" == "." ]]; then
  PARTIAL_DIR_REL="partials"
else
  PARTIAL_DIR_REL="$OUTPUT_DIR_REL/partials"
fi

mkdir -p "$LOG_DIR" "$PROGRESS_DIR" "$PARTIAL_DIR"
export OUTREACH_PROGRESS_DIR="$PROGRESS_DIR"

TUI_MODE=off
if [[ "$NO_TUI" -eq 0 && "$DRY_RUN" -eq 0 && -f "$PROGRESS_SCRIPT" ]]; then
  case "$EXTERNAL_TUI" in
    always)
      TUI_MODE=external
      ;;
    never)
      if [[ -t 1 ]]; then
        TUI_MODE=inline
      else
        TUI_MODE=off
      fi
      ;;
    auto|*)
      if [[ -t 1 ]]; then
        TUI_MODE=inline
      else
        TUI_MODE=external
      fi
      ;;
  esac
fi

echo "workspace:  $REPO_ROOT"
echo "org:        ${#ORG_TEXT} chars"
echo "companies:  ${#COMPANIES[@]}"
echo "jobs:       $JOBS"
echo "rows:       ${ROWS}+"
echo "run_id:     $RUN_ID"
echo "campaign:   $OUTPUT_DIR_REL"
echo "model:      $MODEL"
echo "runner:     $RUNNER"
case "$TUI_MODE" in
  inline)
    echo "tui:        on (inline progress watch; --no-tui / OUTREACH_NO_TUI=1 to disable)"
    echo "progress:   $PROGRESS_DIR"
    ;;
  external)
    echo "tui:        on (external terminal watch; --no-tui / OUTREACH_NO_TUI=1 to disable)"
    echo "progress:   $PROGRESS_DIR"
    ;;
  *)
    echo "tui:        off"
    ;;
esac
echo

progress_init_campaign

count_csv_rows() {
  local csv="$1"
  if [[ ! -f "$csv" ]]; then
    echo 0
    return
  fi
  awk 'NR>1 && NF>0 { c++ } END { print c+0 }' "$csv"
}

write_result() {
  local slug="$1"
  local company="$2"
  local ec="$3"
  local rows="$4"
  local status="$5"
  printf '%s|%s|%s|%s\n' "$company" "$ec" "$rows" "$status" >"$LOG_DIR/${slug}.result"
}

run_one() {
  local company="$1"
  local slug
  slug="$(slugify "$company")"
  local log="$LOG_DIR/${slug}.log"
  local final_csv_rel="$OUTPUT_DIR_REL/${slug}.csv"
  local partial_csv_rel="$PARTIAL_DIR_REL/${slug}.partial.csv"
  if [[ "$OUTPUT_DIR_REL" == "." ]]; then
    final_csv_rel="${slug}.csv"
    partial_csv_rel="partials/${slug}.partial.csv"
  fi
  local csv="$REPO_ROOT/$final_csv_rel"
  local partial_csv="$REPO_ROOT/$partial_csv_rel"
  local prompt
  prompt="$(build_prompt "$company" "$slug" "$ORG_TEXT" "$ROWS" "$final_csv_rel" "$partial_csv_rel")"

  local prompt_file
  prompt_file="$(mktemp)"
  printf '%s\n' "$prompt" >"$prompt_file"
  local cmd_str
  cmd_str="$(build_command_str "$RUNNER" "$prompt_file" "$REPO_ROOT" "$MODEL")"

  if [[ "$DRY_RUN" -eq 1 ]]; then
    {
      echo "=== DRY RUN: $company ==="
      echo "log: $OUTPUT_DIR_REL/logs/${slug}.log"
      echo "csv: $final_csv_rel"
      echo "partial: $partial_csv_rel"
      echo "command:"
      printf '  %s\n' "$cmd_str"
      echo "prompt:"
      echo "$prompt"
      echo
    } | tee "$log"
    rm -f "$prompt_file"
    write_result "$slug" "$company" "0" "0" "dry-run"
    progress_company_done "$slug" "$company" "dry-run" "0" "$csv"
    return 0
  fi

  progress_company_running "$slug" "$company" "$partial_csv"
  if [[ "$TUI_MODE" == "off" ]]; then
    echo "[start] $company  (log: $OUTPUT_DIR_REL/logs/${slug}.log)"
  fi
  set +e
  (
    cd "$REPO_ROOT"
    export OUTREACH_PROGRESS_DIR="$PROGRESS_DIR"
    export OUTREACH_COMPANY_SLUG="$slug"
    export OUTREACH_COMPANY_NAME="$company"
    bash -lc "$cmd_str"
  ) >"$log" 2>&1
  local ec=$?
  rm -f "$prompt_file"
  set -e

  local rows_found status
  local validation="$LOG_DIR/${slug}.validation.txt"
  rm -f "$validation"
  rows_found="$(count_csv_rows "$csv")"
  if [[ $ec -ne 0 ]]; then
    status="agent-failed"
  elif [[ ! -f "$csv" ]]; then
    status="missing-csv"
    ec=1
  elif [[ "$rows_found" -eq 0 ]]; then
    status="email-fail-fast"
    ec=1
  elif ! python3 "$VALIDATE_SCRIPT" "$csv" >"$validation" 2>&1; then
    status="invalid-csv"
    ec=1
  elif [[ "$rows_found" -lt "$ROWS" ]]; then
    status="under-target"
    ec=1
  else
    status="ok"
    rm -f "$partial_csv"
  fi
  if [[ "$status" != "invalid-csv" ]]; then
    rm -f "$validation"
  fi

  write_result "$slug" "$company" "$ec" "$rows_found" "$status"
  record_registry "$company" "$status" "$rows_found" "$final_csv_rel"
  progress_company_done "$slug" "$company" "$status" "$rows_found" "$csv"
  if [[ "$TUI_MODE" == "off" ]]; then
    echo "[done]  $company  exit=$ec  rows=$rows_found  status=$status"
  fi
  return 0
}

PIDS=()
COMPANY_FOR_PID=()

wait_for_slot() {
  while true; do
    local running=0
    local new_pids=()
    local new_companies=()
    local i
    for i in "${!PIDS[@]}"; do
      local pid="${PIDS[$i]}"
      if kill -0 "$pid" 2>/dev/null; then
        running=$((running + 1))
        new_pids+=("$pid")
        new_companies+=("${COMPANY_FOR_PID[$i]}")
      else
        wait "$pid" 2>/dev/null || true
      fi
    done
    PIDS=("${new_pids[@]+"${new_pids[@]}"}")
    COMPANY_FOR_PID=("${new_companies[@]+"${new_companies[@]}"}")
    if [[ $running -lt $JOBS ]]; then
      break
    fi
    sleep 1
  done
}

dispatch_all() {
  local company
  for company in "${COMPANIES[@]}"; do
    wait_for_slot
    run_one "$company" &
    PIDS+=("$!")
    COMPANY_FOR_PID+=("$company")
  done
  for pid in "${PIDS[@]+"${PIDS[@]}"}"; do
    wait "$pid" 2>/dev/null || true
  done
  progress_complete_run
}

WATCH_EC=0
if [[ "$TUI_MODE" == "inline" ]]; then
  dispatch_all &
  DISPATCH_PID=$!
  set +e
  python3 "$PROGRESS_SCRIPT" watch "$PROGRESS_DIR" --exit-status
  WATCH_EC=$?
  set -e
  if kill -0 "$DISPATCH_PID" 2>/dev/null; then
    echo "Waiting for the remaining agents…"
  fi
  wait "$DISPATCH_PID" 2>/dev/null || true
elif [[ "$TUI_MODE" == "external" ]]; then
  set +e
  if open_external_progress_watch; then
    echo "Opened external terminal watching: $PROGRESS_DIR"
  else
    echo "Could not open an external terminal for the progress TUI."
    print_watch_hint
  fi
  set -e
  dispatch_all
else
  dispatch_all
fi

echo
echo "======== summary ========"
printf '%-28s %-6s %-8s %s\n' "COMPANY" "EXIT" "ROWS" "STATUS"
printf '%-28s %-6s %-8s %s\n' "-------" "----" "----" "------"

FAILED=0
GOT_ANY=0
for company in "${COMPANIES[@]}"; do
  slug="$(slugify "$company")"
  result="$LOG_DIR/${slug}.result"
  if [[ ! -f "$result" ]]; then
    printf '%-28s %-6s %-8s %s\n' "$company" "1" "0" "no-result"
    FAILED=1
    continue
  fi
  GOT_ANY=1
  IFS='|' read -r r_company ec rows status <"$result"
  printf '%-28s %-6s %-8s %s\n' "$r_company" "$ec" "$rows" "$status"
  if [[ "$status" != "ok" && "$status" != "dry-run" ]]; then
    FAILED=1
  fi
  if [[ "$status" == "invalid-csv" ]]; then
    echo "    see $OUTPUT_DIR_REL/logs/${slug}.validation.txt"
  fi
done

if [[ $GOT_ANY -eq 0 && $FAILED -eq 0 ]]; then
  echo "(no results recorded)"
  FAILED=1
fi

echo
echo "Saved to folder ${OUTPUT_DIR_REL}/"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "dry-run complete — no agents launched."
  exit 0
fi

if [[ $FAILED -ne 0 || "$WATCH_EC" -ne 0 ]]; then
  echo "one or more companies failed or undershot target (${ROWS}+)." >&2
  exit 1
fi

echo "all companies ok."
exit 0

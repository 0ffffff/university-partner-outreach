#!/usr/bin/env bash
# Wrapper: run campaign orchestrator from repo root.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec bash "$ROOT/skills/university-partner-outreach-campaign/scripts/orchestrate-outreach.sh" "$@"

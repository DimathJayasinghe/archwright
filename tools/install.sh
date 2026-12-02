#!/usr/bin/env bash
# Install the archwright skill into an agent's skills directory.
#
# Usage:
#   bash tools/install.sh --agent claude|codex|gemini|cursor|antigravity|opencode|generic
#                         [--scope user|project]
#                         [--dest DIR] [--dry-run] [--force]
#
# Locations (verified from vendor docs on 2026-12-01 unless noted):
#   claude  user: ~/.claude/skills        project: ./.claude/skills
#   codex   user: ~/.agents/skills        project: ./.agents/skills
#   gemini  user: ~/.agents/skills (alias of ~/.gemini/skills)   project: ./.agents/skills
#   cursor  user: ~/.agents/skills        project: ./.agents/skills   (vendor docs, 2026-12-02)
#   antigravity user: ~/.gemini/config/skills  project: ./.agents/skills   (vendor docs, 2026-12-02)
#   opencode project: ./.agents/skills (seen working; user scope unverified: use generic with --dest)
#   generic requires --dest (the directory that will contain the "archwright" folder)
# Never overwrites an existing install unless --force is given.
set -euo pipefail

AGENT=""
SCOPE="user"
DEST=""
DRY=0
FORCE=0

usage() { sed -n '2,17p' "$0" >&2; }
die() { echo "error: $1" >&2; exit "${2:-2}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --agent) AGENT="${2:-}"; shift 2 ;;
    --scope) SCOPE="${2:-}"; shift 2 ;;
    --dest) DEST="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "unknown argument: $1" ;;
  esac
done

[ -n "$AGENT" ] || { usage; die "--agent is required"; }
case "$SCOPE" in user|project) ;; *) die "--scope must be user or project" ;; esac

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/skills/archwright"
[ -f "$SRC/SKILL.md" ] || die "cannot find $SRC/SKILL.md" 1

if [ -z "$DEST" ]; then
  case "$AGENT:$SCOPE" in
    claude:user) DEST="$HOME/.claude/skills" ;;
    claude:project) DEST="$PWD/.claude/skills" ;;
    codex:user|gemini:user|cursor:user) DEST="$HOME/.agents/skills" ;;
    antigravity:user) DEST="$HOME/.gemini/config/skills" ;;
    codex:project|gemini:project|cursor:project|antigravity:project|opencode:project) DEST="$PWD/.agents/skills" ;;
    opencode:user) die "opencode user-scope path is unverified; use --agent generic --dest DIR" ;;
    generic:*) die "--agent generic requires --dest" ;;
    *) die "unknown agent: $AGENT (use claude, codex, gemini, cursor, antigravity, opencode, or generic)" ;;
  esac
fi

TARGET="$DEST/archwright"

if [ -e "$TARGET" ] && [ "$FORCE" -ne 1 ]; then
  die "$TARGET already exists; use --force to replace it" 1
fi

if [ "$DRY" -eq 1 ]; then
  echo "would copy $SRC -> $TARGET"
  [ -e "$TARGET" ] && echo "would replace the existing install (--force)"
  exit 0
fi

mkdir -p "$DEST"
[ -e "$TARGET" ] && rm -rf "$TARGET"
cp -R "$SRC" "$TARGET"
find "$TARGET" -name '__pycache__' -type d -prune -exec rm -rf {} +
echo "installed archwright to $TARGET"
echo "start a new agent session in your project and ask a system design question to activate it"

#!/usr/bin/env bash
# Collect a diff bundle (stat, name-status, full patch) into one file.
#
# Usage:
#   collect-diff.sh [-C REPO] [--out FILE] [--base REF] [--head REF]
#   collect-diff.sh [-C REPO] [--out FILE] --pr NUMBER
#   collect-diff.sh [-C REPO] [--out FILE] --range A..B
#   collect-diff.sh [-C REPO] [--out FILE] --worktree   # staged + unstaged + branch commits
#
# Defaults: --worktree if nothing is given. -C defaults to the current directory.
# --out defaults to a fresh private mktemp file under $TMPDIR, never inside the repo.
# The output is plain text, meant to be read once, top to bottom.
# The header carries `repo:` and, when gh finds a PR for the change, `pr-url:`.

set -euo pipefail
# The bundle can hold secrets from the diff: keep every file this script writes private.
umask 077

out=""
repo="."
mode="worktree"
base=""
head="HEAD"
pr=""
range=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -C|--repo) repo="$2"; shift 2 ;;
    --out) out="$2"; shift 2 ;;
    --base) base="$2"; mode="branch"; shift 2 ;;
    --head) head="$2"; mode="branch"; shift 2 ;;
    --pr) pr="$2"; mode="pr"; shift 2 ;;
    --range) range="$2"; mode="range"; shift 2 ;;
    --worktree) mode="worktree"; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

# Refs and PR come from the model, which may have read hostile text. Reject anything
# git or gh could parse as an option (e.g. --output=FILE), and pass refs after
# --end-of-options as a second guard.
not_option() { [[ "$2" != -* ]] || { echo "invalid $1: $2" >&2; exit 2; }; }
not_option --base "$base"; not_option --head "$head"; not_option --range "$range"
if [[ "$mode" == pr && ! "$pr" =~ ^([0-9]+|https://[^[:space:]]+/pull/[0-9]+/?)$ ]]; then
  echo "invalid --pr: $pr (want a number or a pull request URL)" >&2; exit 2
fi

[[ -n "$out" ]] || out="$(mktemp "${TMPDIR:-/tmp}/recap-diff-XXXXXXXX")"
out="$(cd "$(dirname "$out")" && pwd)/$(basename "$out")"
cd "$repo"

default_branch() {
  git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null | sed 's#^origin/##' \
    || { git show-ref --verify --quiet refs/heads/main && echo main; } \
    || echo master
}

section() { printf '\n==================== %s ====================\n' "$1"; }

PR_URL_RE='^https://[A-Za-z0-9.-]+/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/pull/[0-9]+$'

# owner/name from the origin remote, or the directory name of the main
# repository (not of a worktree, so every worktree files under one name).
repo_name() {
  local u
  u="$(git remote get-url origin 2>/dev/null || true)"
  u="${u%/}"; u="${u%.git}"
  if [[ "$u" =~ [:/]([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)$ ]]; then
    echo "${BASH_REMATCH[1]}"
  else
    local c
    c="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
    if [[ "$(basename "$c")" == ".git" ]]; then
      basename "$(dirname "$c")"
    else
      basename "$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
    fi
  fi
}

# The URL of the PR whose head is branch $1 (empty: the current branch), as GitHub
# reports it. Printed only when gh finds one and it has the shape of a PR URL.
# Never fails the bundle: no gh, no auth, or no PR just means no pr-url line.
pr_url_for() {
  command -v gh >/dev/null || return 0
  local u
  u="$(gh pr view ${1:+"$1"} --json url --jq .url 2>/dev/null)" || return 0
  [[ "$u" =~ $PR_URL_RE ]] && echo "pr-url: $u"
  return 0
}

current_branch() { git symbolic-ref --quiet --short HEAD 2>/dev/null || true; }

{
  echo "# recap diff bundle"
  echo "mode: $mode"
  echo "generated: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [[ "$mode" == pr && "$pr" =~ ^https://[^/]+/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/pull/ ]]; then
    echo "repo: ${BASH_REMATCH[1]}"
  else
    echo "repo: $(repo_name)"
  fi

  case "$mode" in
    pr)
      echo "pr: $pr"
      pr_url_for "$pr"
      section "PR METADATA"
      gh pr view "$pr" --json number,title,body,state,mergedAt,baseRefName,headRefName,additions,deletions,changedFiles \
        --template '{{.number}} {{.title}}
state: {{.state}}{{if .mergedAt}}  merged: {{.mergedAt}}{{end}}
base: {{.baseRefName}}  head: {{.headRefName}}
+{{.additions}} -{{.deletions}} files: {{.changedFiles}}

{{.body}}
'
      section "FILES"
      gh pr view "$pr" --json files --jq '.files[] | "\(.additions)\t\(.deletions)\t\(.path)"'
      section "PATCH"
      gh pr diff "$pr"
      ;;
    branch)
      if [[ -z "$base" ]]; then
        db="$(default_branch)"
        base="$(git merge-base --end-of-options "origin/$db" "$head" 2>/dev/null || git merge-base --end-of-options "$db" "$head")"
        echo "base: merge-base with $db = $base"
      else
        echo "base: $base"
      fi
      echo "head: $head"
      hb="$head"
      [[ "$hb" == HEAD ]] && hb="$(current_branch)"
      if [[ -n "$hb" ]] && git show-ref --quiet --verify -- "refs/heads/$hb"; then
        pr_url_for "$hb"
      fi
      section "COMMITS"
      git log --oneline --no-decorate --end-of-options "$base..$head"
      section "STAT"
      git diff --stat=120 --end-of-options "$base" "$head"
      section "NAME-STATUS"
      git diff --name-status -M --end-of-options "$base" "$head"
      section "PATCH"
      git diff -M --no-color --end-of-options "$base" "$head"
      ;;
    range)
      echo "range: $range"
      section "COMMITS"
      git log --oneline --no-decorate --end-of-options "$range"
      section "STAT"
      git diff --stat=120 --end-of-options "$range"
      section "NAME-STATUS"
      git diff --name-status -M --end-of-options "$range"
      section "PATCH"
      git diff -M --no-color --end-of-options "$range"
      ;;
    worktree)
      db="$(default_branch)"
      cb="$(current_branch)"
      if [[ -n "$cb" && "$cb" != "$db" ]]; then
        echo "branch: $cb"
        pr_url_for "$cb"
      fi
      mb="$(git merge-base --end-of-options "origin/$db" HEAD 2>/dev/null || git merge-base --end-of-options "$db" HEAD 2>/dev/null || echo "")"
      if [[ -n "$mb" && "$mb" != "$(git rev-parse HEAD)" ]]; then
        echo "branch commits since merge-base with $db ($mb):"
        section "COMMITS"
        git log --oneline --no-decorate --end-of-options "$mb..HEAD"
        section "STAT (committed on branch)"
        git diff --stat=120 --end-of-options "$mb" HEAD
        section "NAME-STATUS (committed on branch)"
        git diff --name-status -M --end-of-options "$mb" HEAD
        section "PATCH (committed on branch)"
        git diff -M --no-color --end-of-options "$mb" HEAD
      fi
      section "STAT (uncommitted: staged + unstaged)"
      git diff --stat=120 --end-of-options HEAD
      section "NAME-STATUS (uncommitted)"
      git diff --name-status -M --end-of-options HEAD
      section "UNTRACKED"
      git ls-files --others --exclude-standard
      section "PATCH (uncommitted)"
      git diff -M --no-color --end-of-options HEAD
      ;;
  esac
} > "$out"

echo "wrote $out ($(wc -l < "$out" | tr -d ' ') lines)"

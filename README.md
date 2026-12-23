# review-map

A Claude Code skill that turns a diff into a map for the reviewer: what
changed and why, contract deltas, file footprint by role, the load-bearing
hunks with notes, and a severity-tagged risk read. Rendered as a styled HTML
page and opened in the browser, with a link to the pull request when there
is one. Every map is kept in a local gallery you can search later.
Everything runs locally; nothing is uploaded.

```
/review-map:review-map 215            # a PR number
/review-map:review-map feat/j2-api    # a branch, diffed against its merge base
/review-map:review-map abc123..def456 # a commit range
/review-map:review-map                # the current work unit (branch commits + working tree)
/review-map:review-map --gallery      # browse every map you have made
```

Installed as a plugin, the command is namespaced as `/review-map:review-map`.
With the symlink install below it is plain `/review-map`.

Flags: `--hunks N`, `--max-lines N`, `--force` (recap a tiny diff anyway),
`--spec <path or issue>` (check the change against a spec),
`--md` (Markdown in chat instead of the page), `--artifact` (publish a
shareable claude.ai page), `--no-save` (keep the page out of the gallery),
`--gallery` (open the gallery).

## What you get

1. Title and a two-sentence brief
2. What changed and why
3. Shape of the change (only when structure changed and the
   [system-map](https://github.com/milenkotomic/system-map) plugin is
   installed): one to three pictures with what was added, changed and removed
4. UI impact (only when rendered UI changed)
5. Contract changes: schema, API, config, permissions, with before/after
6. Open questions the author raised, each checked against the code
7. Against the spec (only with `--spec`): what the spec asked for that is
   missing, what the diff does that was not asked for, and what looks wrong
8. Footprint: changed files grouped by role (Contract, Logic, Wiring, Tests,
   Docs, Generated) with a handwritten-versus-generated split
9. Key changes: an index, then 3 to 8 hunks, notes first, code collapsed
10. Merge risk: whether a revert is enough to undo it, and how far it reaches
11. Review notes tagged Blocker / Should fix / Consider / FYI, blockers first
12. Excluded: what was left out and why

The page header names the repo, what was mapped and the date, and links the
pull request when `gh` finds one: the PR you named, or the open PR for the
branch you mapped. The link comes from GitHub, never from text in the PR.

The structured parts (file list, flags, field names, routes, before/after
code) are copied from the real diff. Only the prose is the model's.

## Gallery

Each map is saved to `~/.review-map/reports/` (the HTML page and its
Markdown), and `~/.review-map/index.html` is rebuilt every time. The gallery
has a rail of repos, each with a dot for its worst finding, and next to it
the history of maps, newest first: date, repo, ref, title, brief, blocker
and should-fix counts, files and lines touched, and the PR link. Search with
`/`, filter by repo, or show only maps with blockers.

The pages contain source code from your diffs, so the directory is created
private (`0700`) and lives outside synced folders like Documents or Desktop.
Set `REVIEW_MAP_HOME` to put it elsewhere. Delete a page and run
`render.py --gallery` (or `/review-map:review-map --gallery`) to drop it from
the index.

## Install

Requires Claude Code, `git`, `gh` (for PR mode) and Python 3.

The plugin is published through my plugin marketplace,
[milenkotomic/claude-plugins](https://github.com/milenkotomic/claude-plugins).
From a shell:

```sh
claude plugin marketplace add milenkotomic/claude-plugins
claude plugin install review-map@milenkotomic
```

Or inside Claude Code: `/plugin marketplace add milenkotomic/claude-plugins`,
then `/plugin install review-map@milenkotomic`. Start a new session and type
`/review-map:review-map`.

### Update

```sh
claude plugin marketplace update milenkotomic
claude plugin update review-map@milenkotomic
```

Restart Claude Code afterwards. The plugin runs from a cached copy, so
changes pushed to this repo reach you only through an update.

### Developing the skill

To edit the skill and see changes without a push and update, use the symlink
install instead:

```sh
git clone https://github.com/milenkotomic/review-map.git ~/Developer/review-map
~/Developer/review-map/install.sh
```

It links `skills/review-map` into `~/.claude/skills/`, so the command is
`/review-map` and edits take effect in the next session. Use one install
method per machine, not both: uninstall the plugin first
(`claude plugin uninstall review-map@milenkotomic`), or remove the
`~/.claude/skills/review-map` link before installing the plugin.

## Configure

The Defaults table at the top of `skills/review-map/SKILL.md` controls hunk
count, hunk length, total length, the tiny-diff threshold and the output
mode. Edit it there.

Colors and type live in the `:root` blocks of `skills/review-map/scripts/render.py`.
The shipped stylesheet follows the Milenko Tomic brand book (Cobalt, Ink,
Paper, Wire; Geist and JetBrains Mono; light and dark). Swap the raw tokens
for your own and nothing else needs to change.

## Layout

```
skills/review-map/
  SKILL.md                 the skill
  scripts/collect-diff.sh  gathers PR / branch / range / working-tree diffs into one bundle
  scripts/render.py        Markdown to styled, sanitized HTML, and the gallery index; Python 3 only
  scripts/vendor/          marked.js 12.0.2 and DOMPurify 3.4.17, inlined into every page
install.sh                 symlink install for developing the skill
.claude-plugin/            plugin.json
evals-live/                one case in the `claude plugin eval` layout, run by hand
```

The case in `evals-live/` recaps PR 215 of `milenkotomic/tv-movie-tracker` and
needs a clone of that repository and a `gh` login, which the eval harness does
not provide. Run its prompt by hand from inside the clone with
`claude --plugin-dir <this repo>` and read the graders as a checklist.

## Credits

The idea of a "reverse plan" built from a diff, and the discipline of
deriving structured blocks mechanically from the diff while the model writes
only prose, come from BuilderIO's
[visual-recap](https://github.com/BuilderIO/skills/tree/main/skills/visual-recap)
skill (MIT). This is an independent rewrite with no hosted dependency; no
text was copied. The merge risk lines and the separate spec check take their
idea from the pr and code-review skills in
[mattpocock/skills](https://github.com/mattpocock/skills) (MIT).

Vendored, unmodified, with their license headers intact:
[marked](https://github.com/markedjs/marked) (MIT) and
[DOMPurify](https://github.com/cure53/DOMPurify) (Apache 2.0 or MPL 2.0).
Both match the cdnjs SRI hashes for their versions.

## License

MIT, see [LICENSE](LICENSE).

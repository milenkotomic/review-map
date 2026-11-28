#!/usr/bin/env python3 -I
"""Render a review-map Markdown file to a standalone HTML page, and keep a gallery of them.

Usage:
  render.py INPUT.md [--repo NAME] [--ref LABEL] [--pr URL] [--home DIR]
      Save the page in the gallery (HOME/reports/<date>-<slug>.html, with the
      Markdown beside it) and rebuild HOME/index.html.
  render.py INPUT.md OUTPUT.html [--repo NAME] [--ref LABEL] [--pr URL]
      Write the page to OUTPUT.html only; the gallery is not touched.
  render.py --gallery [--home DIR]
      Rebuild HOME/index.html from the saved pages.

HOME is --home, else $REVIEW_MAP_HOME, else ~/.review-map. Pages hold source
code, so HOME is created private (0700) and stays out of synced folders.

--pr takes the pull request URL; it becomes a link in the page header and on
the gallery entry. Anything that is not shaped like https://host/owner/repo/pull/N
is dropped with a warning.

GitHub-flavored Markdown via marked.js, sanitized with DOMPurify. Both are
vendored in vendor/ and inlined, so the page is fully offline. The Markdown is
untrusted (it quotes diffs and PR bodies), so it is embedded as a JSON string,
parsed in the browser, and sanitized before it touches the DOM; a
Content-Security-Policy allows only the page's own inline scripts (by hash)
and no network access. Diff fences get per-line add/remove coloring,
<details> blocks collapse, and review-note severities (Blocker, Should fix,
Consider, FYI) become badges.

Each page also carries a <script type="application/json" id="review-map-meta">
block (title, brief, repo, ref, PR URL, severity counts, footprint totals)
that the gallery reads. The gallery is rendered here in Python, every value
HTML-escaped; its only script filters the list by repo, search and blockers.

Styling follows the Milenko Tomic brand book (claude.ai/design project
"Milenko Tomic - Brand Book"): Cobalt / Ink / Paper / Wire tokens, Geist for
text, JetBrains Mono for code and labels, 1px Wire borders, 8px cards, 4px
badges, semantic green / amber / red used only where meaning requires them.
Dark mode is the brand's Inverted Ink surface. Fonts are expected to be
installed locally (they are in the brand book's fonts/ folder); the stacks
fall back to system fonts. Tokens live in the :root blocks below; change them
there only.
"""
import argparse
import base64
import datetime
import hashlib
import html
import json
import os
import pathlib
import re
import sys

VENDOR = pathlib.Path(__file__).resolve().parent / "vendor"
PR_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/pull/(\d+)/?$")
META_RE = re.compile(r'<script type="application/json" id="review-map-meta">(.*?)</script>', re.S)
SEVERITIES = {"blocker": "blocker", "should fix": "shouldfix", "consider": "consider", "fyi": "fyi"}

# Shared by the report and the gallery: brand tokens, base, and the top strip.
BASE_CSS = """
/* ---- Brand tokens (raw) ---- */
:root {
  --cobalt: #1B4DCC; --cobalt-deep: #143CA0; --azure: #5B8DEF; --azure-soft: #C9D8FA;
  --ink: #0A1530; --ink-2: #2A3454; --ink-3: #58607A;
  --paper: #F4F5F8; --paper-2: #ECEEF3; --white: #FFFFFF;
  --wire: #D4D9E4; --wire-strong: #B7BFD0;
  --success: #10A37F; --warning: #E0A106; --error: #D14836;
  --font-sans: "Geist", "Geist Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --radius-sm: 4px; --radius-md: 8px;
  --size: 17px;
}
/* ---- Semantic tokens, light (Paper) ---- */
:root {
  --bg: var(--paper); --bg-elev: var(--white); --bg-alt: var(--paper-2);
  --fg: var(--ink); --fg-muted: var(--ink-2); --fg-subtle: var(--ink-3);
  --accent: var(--cobalt); --accent-hi: var(--azure); --mark: var(--cobalt);
  --border: var(--wire); --border-strong: var(--wire-strong);
  --code-bg: var(--paper-2);
  --pre-bg: var(--ink); --pre-fg: var(--paper);
  --add-bg: rgba(16, 163, 127, 0.22); --add-fg: #8FE8CF;
  --del-bg: rgba(209, 72, 54, 0.26); --del-fg: #F7B0A6;
  --badge-error-bg: rgba(209, 72, 54, 0.12); --badge-error-fg: #A03325;
  --badge-warning-bg: rgba(224, 161, 6, 0.18); --badge-warning-fg: #8C6500;
  --badge-info-bg: rgba(27, 77, 204, 0.10); --badge-info-fg: var(--cobalt);
  --badge-neutral-bg: var(--paper-2); --badge-neutral-fg: var(--ink-3);
  --banner-ok-bg: rgba(16, 163, 127, 0.10); --banner-ok-fg: #0B7A60;
  --banner-bad-bg: rgba(209, 72, 54, 0.10); --banner-bad-fg: #A03325;
}
/* ---- Semantic tokens, dark (Inverted Ink) ---- */
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: var(--ink); --bg-elev: #111D3E; --bg-alt: #16234A;
  --fg: var(--paper); --fg-muted: #C3CADB; --fg-subtle: #8A94B0;
  --accent: var(--azure); --accent-hi: #8FB0F5; --mark: var(--azure);
  --border: #243359; --border-strong: #35466F;
  --code-bg: #16234A;
  --pre-bg: #060D22; --pre-fg: var(--paper);
  --add-bg: rgba(16, 163, 127, 0.20); --add-fg: #8FE8CF;
  --del-bg: rgba(209, 72, 54, 0.24); --del-fg: #F7B0A6;
  --badge-error-bg: rgba(209, 72, 54, 0.22); --badge-error-fg: #F7B0A6;
  --badge-warning-bg: rgba(224, 161, 6, 0.22); --badge-warning-fg: #F2CF6B;
  --badge-info-bg: rgba(91, 141, 239, 0.18); --badge-info-fg: #9DBBF7;
  --badge-neutral-bg: #1C2A55; --badge-neutral-fg: #A9B3CC;
  --banner-ok-bg: rgba(16, 163, 127, 0.14); --banner-ok-fg: #8FE8CF;
  --banner-bad-bg: rgba(209, 72, 54, 0.16); --banner-bad-fg: #F7B0A6;
} }
:root[data-theme="dark"] {
  --bg: var(--ink); --bg-elev: #111D3E; --bg-alt: #16234A;
  --fg: var(--paper); --fg-muted: #C3CADB; --fg-subtle: #8A94B0;
  --accent: var(--azure); --accent-hi: #8FB0F5; --mark: var(--azure);
  --border: #243359; --border-strong: #35466F;
  --code-bg: #16234A;
  --pre-bg: #060D22; --pre-fg: var(--paper);
  --add-bg: rgba(16, 163, 127, 0.20); --add-fg: #8FE8CF;
  --del-bg: rgba(209, 72, 54, 0.24); --del-fg: #F7B0A6;
  --badge-error-bg: rgba(209, 72, 54, 0.22); --badge-error-fg: #F7B0A6;
  --badge-warning-bg: rgba(224, 161, 6, 0.22); --badge-warning-fg: #F2CF6B;
  --badge-info-bg: rgba(91, 141, 239, 0.18); --badge-info-fg: #9DBBF7;
  --badge-neutral-bg: #1C2A55; --badge-neutral-fg: #A9B3CC;
  --banner-ok-bg: rgba(16, 163, 127, 0.14); --banner-ok-fg: #8FE8CF;
  --banner-bad-bg: rgba(209, 72, 54, 0.16); --banner-bad-fg: #F7B0A6;
}

/* ---- Base ---- */
html { background: var(--bg); }
body { margin: 0; color: var(--fg); background: var(--bg); font: 400 var(--size)/1.55 var(--font-sans);
  font-feature-settings: "ss01", "cv11"; -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility; }
::selection { background: var(--azure-soft); color: var(--ink); }
.strip { font: 500 12px/1 var(--font-mono); letter-spacing: 0.04em; text-transform: uppercase; color: var(--fg-subtle);
  border-bottom: 1px solid var(--border); padding: 10px 24px; display: flex; gap: 20px; align-items: center; background: var(--bg-elev); }
.strip .mark { color: var(--fg); text-transform: none; letter-spacing: 0; font-weight: 600; }
.strip .mark b { color: var(--mark); font-weight: 600; }
.strip .cursor { display: inline-block; width: 7px; height: 12px; background: var(--mark); vertical-align: -1px; margin-left: 2px;
  animation: blink 1.1s steps(1) 3; }
@keyframes blink { 50% { opacity: 0; } }
.strip .sep { color: var(--border-strong); }
.strip a { color: var(--fg-subtle); }
.strip a:hover { color: var(--accent); }
.strip .keep { text-transform: none; letter-spacing: 0; }
.strip .pr { margin-left: auto; color: var(--accent); border: 1px solid var(--border-strong); border-radius: var(--radius-sm);
  padding: 5px 8px; margin-top: -5px; margin-bottom: -5px; background-image: none; }
.strip .pr:hover { border-color: var(--accent); color: var(--accent-hi); }
footer { max-width: 1040px; margin: 0 auto; padding: 0 24px 40px; color: var(--fg-subtle); font: 400 12px/1.5 var(--font-mono); }
a { color: var(--accent); text-decoration: none; background: linear-gradient(currentColor, currentColor) 0 100% / 0 1px no-repeat;
  transition: background-size 200ms cubic-bezier(0.2, 0, 0, 1); }
a:hover { background-size: 100% 1px; color: var(--accent-hi); }
.badge { display: inline-flex; align-items: center; gap: 6px; font: 500 10.5px/1 var(--font-mono); letter-spacing: 0.04em;
  text-transform: uppercase; padding: 4px 8px; border-radius: var(--radius-sm); margin-right: 10px; vertical-align: 2px; white-space: nowrap; }
.badge.blocker { background: var(--badge-error-bg); color: var(--badge-error-fg); }
.badge.shouldfix { background: var(--badge-warning-bg); color: var(--badge-warning-fg); }
.badge.consider { background: var(--badge-info-bg); color: var(--badge-info-fg); }
.badge.fyi { background: var(--badge-neutral-bg); color: var(--badge-neutral-fg); }
.badge.ok { background: var(--banner-ok-bg); color: var(--banner-ok-fg); }
"""

REPORT_CSS = """
article { max-width: 1040px; margin: 0 auto; padding: 40px 24px 80px; }

/* ---- Shape of the change: figures from system-map, recoloured with this page's tokens ---- */
.shape { margin: 18px 0 8px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--bg-elev); overflow-x: auto; }
.shape svg { display: block; margin: 0 auto; max-width: 100%; height: auto; }
#out .shape svg { --sm-bg: var(--bg-elev); --sm-panel: var(--bg-alt); --sm-fg: var(--fg); --sm-muted: var(--fg-subtle);
  --sm-line: var(--fg-subtle); --sm-border: var(--border-strong); --sm-soft: var(--bg-alt); --sm-accent: var(--accent);
  --sm-add: var(--banner-ok-fg); --sm-mod: var(--badge-warning-fg); --sm-del: var(--badge-error-fg); --sm-leak: var(--error); }

/* ---- Type ---- */
h1 { font-size: 2.1em; font-weight: 600; line-height: 1.1; letter-spacing: -0.018em; margin: 0 0 10px; }
h1 + p { font-size: 1.15em; line-height: 1.45; color: var(--fg-muted); margin: 0 0 8px; }
h2 { font-size: 1.5em; font-weight: 600; line-height: 1.15; letter-spacing: -0.012em; margin: 48px 0 14px; padding-bottom: 8px;
  border-bottom: 1px solid var(--border); }
h3 { font: 600 0.95em/1.4 var(--font-mono); letter-spacing: 0; margin: 32px 0 6px; color: var(--fg); }
h3 code { font-size: 1em; background: none; border: 0; padding: 0; }
p, li { max-width: 80ch; text-wrap: pretty; }
li { margin: 4px 0; }
strong { font-weight: 600; }

/* ---- Code ---- */
code { font-family: var(--font-mono); font-feature-settings: "calt" 0; font-size: 0.9em; background: var(--code-bg);
  padding: 2px 6px; border-radius: var(--radius-sm); border: 1px solid var(--border); color: var(--fg); }
pre { font-family: var(--font-mono); font-size: 13.5px; line-height: 1.55; background: var(--pre-bg); color: var(--pre-fg);
  padding: 16px; border-radius: var(--radius-md); overflow-x: auto; margin: 10px 0; }
pre code { background: transparent; border: 0; padding: 0; color: inherit; font-size: inherit; }
pre.diff span { display: block; margin: 0 -16px; padding: 0 16px; }
pre.diff .add { background: var(--add-bg); color: var(--add-fg); }
pre.diff .del { background: var(--del-bg); color: var(--del-fg); }
pre.diff .ell { color: var(--fg-subtle); }

/* ---- Tables ---- */
table { border-collapse: separate; border-spacing: 0; width: 100%; margin: 14px 0 20px; font-size: 0.9em; background: var(--bg-elev);
  border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; }
th, td { border-bottom: 1px solid var(--border); padding: 9px 14px; text-align: left; vertical-align: top; }
th + th, td + td { border-left: 1px solid var(--border); }
th { font: 500 11px/1.2 var(--font-mono); letter-spacing: 0.04em; text-transform: uppercase; color: var(--fg-subtle); background: var(--bg-alt); }
tr:last-child td { border-bottom: 0; }
tr.role td { background: var(--bg-alt); font: 500 11px/1.2 var(--font-mono); letter-spacing: 0.04em; text-transform: uppercase;
  color: var(--accent); padding: 7px 14px; }
tr.role td strong { font-weight: 500; }
tr.generated td { color: var(--fg-subtle); }
td code { font-size: 0.92em; }

/* ---- Collapsibles ---- */
details { border: 1px solid var(--border); border-radius: var(--radius-md); padding: 10px 16px; margin: 12px 0 26px; background: var(--bg-elev);
  transition: border-color 120ms cubic-bezier(0.2, 0, 0, 1); }
details:hover { border-color: var(--border-strong); }
details[open] { padding-bottom: 6px; }
summary { cursor: pointer; font: 500 12px/1 var(--font-mono); letter-spacing: 0.04em; text-transform: uppercase; color: var(--fg-subtle); }
summary::marker { color: var(--accent); }
details pre { margin-top: 12px; }

/* ---- Badges and banners ---- */
.banner { border: 1px solid var(--border); border-left: 3px solid; border-radius: var(--radius-md); padding: 10px 16px; max-width: none; }
.banner.ok { background: var(--banner-ok-bg); border-left-color: var(--success); color: var(--banner-ok-fg); }
.banner.bad { background: var(--banner-bad-bg); border-left-color: var(--error); color: var(--banner-bad-fg); }
ol.index { padding-left: 1.4em; }
ol.index li::marker { font-family: var(--font-mono); color: var(--fg-subtle); }
@media (max-width: 640px) { :root { --size: 16px; } article { padding: 24px 16px 60px; } .strip { padding: 10px 16px; gap: 12px; } }
"""

HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="__CSP__">
<title>__TITLE__</title>
<style>__CSS__</style></head><body>
<div class="strip">
  <span class="mark"><b>$</b>mt.c<span class="cursor"></span></span>
  __STRIP__
</div>
"""

PAGE = HEAD + """<article id="out"></article>
<template id="shapes">__SHAPES__</template>
<footer>facts in tables and hunks come from the diff // prose is the model's reading</footer>
<script type="application/json" id="review-map-meta">__META__</script>
<script id="src" type="application/json">__MD__</script>
<script>__MARKED__</script>
<script>__PURIFY__</script>
<script>__MAIN__</script>
</body></html>
"""

# Raw string: the backslashes below are JavaScript escapes, passed through as is.
MAIN_JS = r"""
const md = JSON.parse(document.getElementById('src').textContent);
marked.setOptions({ gfm: true, breaks: false });
const out = document.getElementById('out');
// The Markdown quotes untrusted diffs and PR text: never insert it unsanitized.
// Styles are forbidden too: the CSP allows inline styles, so raw HTML could restyle the page.
out.innerHTML = DOMPurify.sanitize(marked.parse(md), { FORBID_TAGS: ['style'], FORBID_ATTR: ['style'] });

// Diff coloring per line.
for (const block of document.querySelectorAll('pre > code.language-diff')) {
  block.parentElement.classList.add('diff');
  const esc = s => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
  block.innerHTML = block.textContent.replace(/\n$/, '').split('\n').map(l => {
    const cls = l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : l.trim() === '...' ? 'ell' : 'ctx';
    return '<span class="' + cls + '">' + (esc(l) || ' ') + '</span>';
  }).join('');
}

// Footprint: bold single-cell rows are role headers; rows under "Generated" are muted.
for (const table of out.querySelectorAll('table')) {
  let generated = false;
  for (const row of table.querySelectorAll('tbody tr')) {
    const first = row.cells[0];
    const isRole = first && first.querySelector('strong') && [...row.cells].slice(1).every(c => !c.textContent.trim());
    if (isRole) { row.classList.add('role'); generated = /generated/i.test(first.textContent); }
    else if (generated) row.classList.add('generated');
  }
}

// Review notes: severity badges and the blocker banner.
const sev = { 'blocker': 'blocker', 'should fix': 'shouldfix', 'consider': 'consider', 'fyi': 'fyi' };
for (const strong of out.querySelectorAll('li > strong')) {
  const key = strong.textContent.trim().toLowerCase().replace(/:$/, '');
  if (!sev[key]) continue;
  const badge = document.createElement('span');
  badge.className = 'badge ' + sev[key];
  badge.textContent = strong.textContent.replace(/:$/, '');
  strong.replaceWith(badge);
  const next = badge.nextSibling;
  if (next && next.nodeType === 3) next.textContent = next.textContent.replace(/^\s*:\s*/, '');
}
// Shape of the change: figures drawn by system-map, passed with --shape. They
// are not part of the Markdown, so they skip the sanitizer; render.py checks them.
const shapes = document.getElementById('shapes').content;
if (shapes.childElementCount) {
  const heads = [...out.querySelectorAll('h2')];
  let at = heads.find(h => /shape of the change/i.test(h.textContent));
  if (!at) {
    at = document.createElement('h2');
    at.textContent = 'Shape of the change';
    const before = heads.find(h => /footprint/i.test(h.textContent));
    if (before) before.before(at); else out.append(at);
  }
  at.after(shapes);
}

for (const h of out.querySelectorAll('h2')) {
  if (/review notes/i.test(h.textContent)) {
    const p = h.nextElementSibling;
    if (p && p.tagName === 'P') p.classList.add('banner', /^no blockers/i.test(p.textContent) ? 'ok' : 'bad');
  }
  if (/key changes/i.test(h.textContent)) {
    const ol = h.nextElementSibling;
    if (ol && ol.tagName === 'OL') ol.classList.add('index');
  }
}
"""


def inline_js(code):
    """Make JS safe inside <script>: no sequence may end or re-enter script data.

    Both sequences only occur inside string or regex literals in the vendored
    files, where \\x3C is an equivalent escape for '<'.
    """
    return re.sub(r"<(?=/script|!--)", r"\\x3C", code, flags=re.IGNORECASE)


def csp_hash(code):
    return "'sha256-" + base64.b64encode(hashlib.sha256(code.encode("utf-8")).digest()).decode() + "'"


def json_for_script(value):
    """JSON with every '<', '>' and '&' escaped cannot close a <script>, whatever its case."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def fill(template, values):
    """One pass, so a placeholder that appears inside a substituted value is never expanded."""
    return re.sub("|".join(map(re.escape, values)), lambda m: values[m.group(0)], template)


def esc(value):
    return html.escape(str(value), quote=True)


def clean_pr_url(url):
    if not url:
        return ""
    if PR_URL_RE.match(url):
        return url.rstrip("/")
    print(f"warning: ignoring --pr {url!r}: not a pull request URL", file=sys.stderr)
    return ""


def pr_label(url):
    m = PR_URL_RE.match(url or "")
    return f"PR #{m.group(1)}" if m else ""


def plain(text):
    """Markdown inline text to plain text, for the gallery entry."""
    text = re.sub(r"!?\[([^\]]*)\]\((?:[^()]|\([^)]*\))*\)", r"\1", text)
    text = re.sub(r"[`*]+", "", text)
    return " ".join(text.split())


def read_markdown(md):
    """Title, brief, severity counts and footprint totals, read from the recap itself."""
    title, brief, section = "", [], ""
    counts = dict.fromkeys(SEVERITIES.values(), 0)
    files = additions = deletions = 0
    lines = md.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    if brief:
                        break
                    continue
                if nxt.startswith("#"):
                    break
                brief.append(nxt.strip())
            continue
        if line.startswith("## "):
            section = line[3:].strip().lower()
            continue
        if "review notes" in section:
            m = re.match(r"\s*[-*]\s+\*\*([A-Za-z ]+?):?\*\*", line)
            if m and m.group(1).strip().lower() in SEVERITIES:
                counts[SEVERITIES[m.group(1).strip().lower()]] += 1
        elif "footprint" in section and line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and re.fullmatch(r"[AMDR]\d*", cells[1]):
                files += 1
                m = re.match(r"\+?(\d+)(?:\s*[-−](\d+))?", cells[2].replace(",", ""))
                if m:
                    additions += int(m.group(1))
                    deletions += int(m.group(2) or 0)
    return {
        "title": plain(title) or "Review map",
        "brief": plain(" ".join(brief))[:400],
        "counts": counts,
        "files": files,
        "additions": additions,
        "deletions": deletions,
    }


def report_strip(meta, in_gallery):
    parts = ['<span class="sep">//</span>'
             + ('<a href="../index.html" title="All review maps">review-map</a>' if in_gallery else "<span>review-map</span>")]
    if meta["repo"]:
        parts.append(f'<span class="sep">//</span><span class="keep">{esc(meta["repo"])}</span>')
    if meta["ref"]:
        parts.append(f'<span class="sep">//</span><span class="keep">{esc(meta["ref"])}</span>')
    parts.append(f'<span class="sep">//</span><span>{esc(meta["created"][:10])}</span>')
    if meta["pr_url"]:
        parts.append(f'<a class="pr" href="{esc(meta["pr_url"])}" target="_blank" rel="noopener noreferrer"'
                     f' title="Open the pull request">{esc(pr_label(meta["pr_url"]))} ↗</a>')
    return "\n  ".join(parts)


SHAPE_BAD = re.compile(r"<script|<foreignObject|<iframe|<image|<use|\son\w+\s*=|javascript:|href\s*=|url\(\s*[\"']?(?!#)", re.IGNORECASE)


def read_shape(path):
    """A figure from `map.py svg`. It goes into the page unsanitized, so anything
    that could run code or reach the network is refused rather than cleaned."""
    svg = pathlib.Path(path).read_text(encoding="utf-8")
    svg = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", svg)
    if not svg.startswith("<svg") or not svg.rstrip().endswith("</svg>"):
        raise SystemExit(f"{path}: not an SVG file")
    hit = SHAPE_BAD.search(svg)
    if hit:
        raise SystemExit(f"{path}: refused, it contains '{hit.group(0).strip()}'. Pass only figures written by system-map's map.py svg.")
    return '<figure class="shape">' + svg.strip() + "</figure>"


def render_report(md, repo, ref, pr_url, in_gallery, shapes=()):
    scripts = [
        inline_js((VENDOR / "marked.min.js").read_text(encoding="utf-8")),
        inline_js((VENDOR / "purify.min.js").read_text(encoding="utf-8")),
        MAIN_JS,
    ]
    csp = ("default-src 'none'; script-src " + " ".join(csp_hash(c) for c in scripts)
           + "; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'")
    meta = {
        "version": 1,
        **read_markdown(md),
        "repo": (repo or "").strip()[:120],
        "ref": (ref or "").strip()[:160],
        "pr_url": clean_pr_url(pr_url),
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    page = fill(PAGE, {
        "__CSP__": csp,
        "__TITLE__": esc(meta["title"]),
        "__CSS__": BASE_CSS + REPORT_CSS,
        "__STRIP__": report_strip(meta, in_gallery),
        "__META__": json_for_script(meta),
        "__MD__": json_for_script(md),
        "__SHAPES__": "".join(read_shape(p) for p in shapes),
        "__MARKED__": scripts[0],
        "__PURIFY__": scripts[1],
        "__MAIN__": scripts[2],
    })
    return page, meta


# ---------------------------------------------------------------- gallery

GALLERY_CSS = """
main { max-width: 1120px; margin: 0 auto; padding: 40px 24px 64px; }
h1 { font-size: 2.1em; font-weight: 600; line-height: 1.1; letter-spacing: -0.018em; margin: 0 0 8px; }
.lede { color: var(--fg-muted); margin: 0 0 28px; }
.toolbar { display: flex; flex-wrap: wrap; gap: 12px 16px; align-items: center; margin-bottom: 28px; }
#q { flex: 1 1 280px; font: 400 15px/1.4 var(--font-sans); color: var(--fg); background: var(--bg-elev);
  border: 1px solid var(--border); border-radius: var(--radius-md); padding: 9px 12px; outline: none; }
#q:focus { border-color: var(--accent); }
.toggle { font: 500 12px/1 var(--font-mono); letter-spacing: 0.04em; text-transform: uppercase; color: var(--fg-subtle);
  display: inline-flex; gap: 8px; align-items: center; cursor: pointer; }
.toggle input { accent-color: var(--accent); margin: 0; }
#count { font: 500 12px/1 var(--font-mono); color: var(--fg-subtle); margin-left: auto; }
.split { display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 36px; align-items: start; }
.rail { position: sticky; top: 16px; display: flex; flex-direction: column; gap: 4px; }
.rail button { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; font: 500 13px/1.3 var(--font-mono);
  color: var(--fg-muted); background: none; border: 1px solid transparent; border-radius: var(--radius-md); padding: 9px 10px; cursor: pointer; }
.rail button:hover { background: var(--bg-alt); }
.rail button:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.rail button[aria-pressed="true"] { background: var(--bg-elev); border-color: var(--border); color: var(--fg); }
.rail .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--success); }
.rail .dot.shouldfix { background: var(--warning); }
.rail .dot.blocker { background: var(--error); }
.rail .dot.none { background: none; }
.rail .name { flex: 1; overflow-wrap: anywhere; }
.rail .n { color: var(--fg-subtle); }
.history { list-style: none; margin: 0; padding: 0 0 0 20px; border-left: 1px solid var(--border); }
.map { position: relative; padding: 0 0 28px 8px; }
.map[hidden] { display: none; }
.map::before { content: ""; position: absolute; left: -25px; top: 6px; width: 9px; height: 9px; border-radius: 50%;
  background: var(--bg); border: 2px solid var(--success); }
.map.shouldfix::before { border-color: var(--warning); }
.map.blocker::before { border-color: var(--error); }
.map .where { font: 500 11.5px/1.4 var(--font-mono); color: var(--fg-subtle); overflow-wrap: anywhere; }
.map h2 { font-size: 1.12em; font-weight: 600; line-height: 1.3; margin: 2px 0 4px; }
.map h2 a { color: var(--fg); background-image: none; }
.map h2 a:hover { color: var(--accent); }
.map p { margin: 0 0 8px; color: var(--fg-muted); font-size: 0.94em; line-height: 1.55; max-width: 68ch; }
.facts { display: flex; flex-wrap: wrap; gap: 6px 0; align-items: center; }
.facts .badge { margin-right: 6px; vertical-align: 0; }
.facts .lines { font: 500 11.5px/1 var(--font-mono); color: var(--fg-subtle); margin-right: 10px; }
.facts .add { color: var(--success); }
.facts .del { color: var(--error); }
.facts .pr { font: 500 11.5px/1 var(--font-mono); }
.empty { color: var(--fg-subtle); }
.empty[hidden] { display: none; }
@media (max-width: 760px) { :root { --size: 16px; } main { padding: 24px 16px 48px; } .strip { padding: 10px 16px; gap: 12px; }
  .split { grid-template-columns: 1fr; gap: 20px; } .rail { position: static; flex-direction: row; flex-wrap: wrap; }
  .rail button { width: auto; } }
"""

GALLERY_JS = r"""
const q = document.getElementById('q'), onlyBlockers = document.getElementById('blockers');
const count = document.getElementById('count'), empty = document.getElementById('empty');
const maps = [...document.querySelectorAll('.map')], rail = [...document.querySelectorAll('.rail button')];
let repo = '';
function apply() {
  const terms = q.value.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  for (const map of maps) {
    const ok = (!repo || map.dataset.repo === repo) && (!onlyBlockers.checked || map.dataset.blockers !== '0')
      && terms.every(t => map.dataset.text.includes(t));
    map.hidden = !ok;
    if (ok) shown++;
  }
  count.textContent = shown === maps.length ? maps.length + (maps.length === 1 ? ' map' : ' maps') : shown + ' of ' + maps.length;
  empty.hidden = shown > 0 || maps.length === 0;
}
function pick(name, remember) {
  repo = rail.some(b => b.dataset.repo === name) ? name : '';
  for (const b of rail) b.setAttribute('aria-pressed', String(b.dataset.repo === repo));
  // The hash keeps the chosen repo across a visit to a report and back.
  if (remember) { try { history.replaceState(null, '', repo ? '#' + encodeURIComponent(repo) : location.pathname + location.search); } catch (e) {} }
  apply();
}
for (const b of rail) b.addEventListener('click', () => pick(b.dataset.repo, true));
q.addEventListener('input', apply);
onlyBlockers.addEventListener('change', apply);
document.addEventListener('keydown', e => {
  if (e.key === '/' && document.activeElement !== q) { e.preventDefault(); q.focus(); }
  else if (e.key === 'Escape' && document.activeElement === q) { q.value = ''; apply(); q.blur(); }
});
function fromHash() {
  let name = '';
  try { name = decodeURIComponent(location.hash.slice(1)); } catch (e) {}
  pick(name, false);
}
window.addEventListener('hashchange', fromHash);
fromHash();
"""


def home_dir(arg):
    return pathlib.Path(arg or os.environ.get("REVIEW_MAP_HOME") or "~/.review-map").expanduser()


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "review-map"


def load_meta(path):
    """The meta block of a saved page, coerced to known fields. The values are untrusted."""
    m = META_RE.search(path.read_text(encoding="utf-8", errors="replace"))
    if not m:
        return None
    try:
        raw = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    text = lambda k, n: str(raw.get(k) or "")[:n]
    num = lambda v: v if isinstance(v, int) and v >= 0 else 0
    counts = raw.get("counts") if isinstance(raw.get("counts"), dict) else {}
    url = text("pr_url", 300)
    return {
        "file": path.name,
        "title": text("title", 200) or path.stem,
        "brief": text("brief", 400),
        "repo": text("repo", 120),
        "ref": text("ref", 160),
        "pr_url": url if PR_URL_RE.match(url) else "",
        "created": text("created", 25),
        "counts": {k: num(counts.get(k)) for k in SEVERITIES.values()},
        "files": num(raw.get("files")),
        "additions": num(raw.get("additions")),
        "deletions": num(raw.get("deletions")),
    }


def worst(counts):
    return "blocker" if counts["blocker"] else "shouldfix" if counts["shouldfix"] else "clean"


def gallery_item(r):
    c = r["counts"]
    badges = []
    if c["blocker"]:
        badges.append(f'<span class="badge blocker">{c["blocker"]} blocker{"s" if c["blocker"] != 1 else ""}</span>')
    else:
        badges.append('<span class="badge ok">no blockers</span>')
    if c["shouldfix"]:
        badges.append(f'<span class="badge shouldfix">{c["shouldfix"]} should fix</span>')
    if r["files"]:
        badges.append(f'<span class="lines">{r["files"]} file{"s" if r["files"] != 1 else ""}</span>')
    if r["additions"] or r["deletions"]:
        badges.append(f'<span class="lines"><span class="add">+{r["additions"]}</span> <span class="del">−{r["deletions"]}</span></span>')
    if r["pr_url"]:
        badges.append(f'<a class="pr" href="{esc(r["pr_url"])}" target="_blank" rel="noopener noreferrer">'
                      f'{esc(pr_label(r["pr_url"]))} ↗</a>')
    where = " · ".join(esc(x) for x in (r["created"][:16].replace("T", " "), r["repo"], r["ref"]) if x)
    search = " ".join((r["title"], r["brief"], r["repo"], r["ref"], pr_label(r["pr_url"]))).lower()
    return (f'<li class="map {worst(c)}" data-repo="{esc(r["repo"])}" data-blockers="{c["blocker"]}" data-text="{esc(search)}">\n'
            f'  <div class="where">{where}</div>\n'
            f'  <h2><a href="reports/{esc(r["file"])}">{esc(r["title"])}</a></h2>\n'
            + (f'  <p>{esc(r["brief"])}</p>\n' if r["brief"] else "")
            + f'  <div class="facts">{"".join(badges)}</div>\n</li>')


def build_gallery(home):
    reports_dir = home / "reports"
    entries, skipped = [], 0
    for path in reports_dir.glob("*.html") if reports_dir.is_dir() else []:
        meta = load_meta(path)
        if meta is None:
            skipped += 1
            continue
        entries.append(meta)
    entries.sort(key=lambda r: (r["created"], r["file"]), reverse=True)

    # One rail entry per repo, with the worst finding among its maps as the dot.
    repos = {}
    for r in entries:
        if r["repo"]:
            n, state = repos.get(r["repo"], (0, "clean"))
            mine = worst(r["counts"])
            rank = ("clean", "shouldfix", "blocker")
            repos[r["repo"]] = (n + 1, max(state, mine, key=rank.index))
    rail = "".join(
        f'<button type="button" data-repo="{esc(name)}" aria-pressed="false">'
        f'<span class="dot {state}"></span><span class="name">{esc(name)}</span><span class="n">{n}</span></button>'
        for name, (n, state) in sorted(repos.items(), key=lambda kv: (-kv[1][0], kv[0].lower())))
    rail = ('<nav class="rail" aria-label="Repositories"><button type="button" data-repo="" aria-pressed="true">'
            f'<span class="dot none"></span><span class="name">All repos</span><span class="n">{len(entries)}</span></button>'
            + rail + "</nav>")
    blockers = sum(1 for r in entries if r["counts"]["blocker"])
    lede = (f"{len(entries)} map{'s' if len(entries) != 1 else ''} across {len(repos)} repo{'s' if len(repos) != 1 else ''}"
            + (f", {blockers} with blockers" if blockers else "") + ". Newest first." if entries
            else "No maps yet. Run /review-map on a PR, branch or working tree and it lands here.")
    body = f"""<main>
<h1>Review maps</h1>
<p class="lede">{esc(lede)}</p>
<div class="toolbar">
  <input type="search" id="q" placeholder="Search titles, briefs, branches, PRs   /" autocomplete="off" spellcheck="false" aria-label="Search review maps">
  <label class="toggle"><input type="checkbox" id="blockers"> with blockers</label>
  <span id="count" aria-live="polite"></span>
</div>
<div class="split">
{rail}
<div>
<ol class="history">
{chr(10).join(gallery_item(r) for r in entries)}
</ol>
<p class="empty" id="empty" hidden>No maps match.</p>
</div>
</div>
</main>
<footer>{esc(str(reports_dir))} // delete a page there and run render.py --gallery to drop it</footer>
<script>{GALLERY_JS}</script>
</body></html>
"""
    csp = ("default-src 'none'; script-src " + csp_hash(GALLERY_JS)
           + "; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'")
    strip = '<span class="sep">//</span><span>review-map</span><span class="sep">//</span><span>gallery</span>'
    page = fill(HEAD, {"__CSP__": csp, "__TITLE__": "Review maps", "__CSS__": BASE_CSS + GALLERY_CSS, "__STRIP__": strip})
    page += body
    index = home / "index.html"
    index.write_text(page, encoding="utf-8")
    return index, len(entries), skipped


def main():
    ap = argparse.ArgumentParser(description="Render a review-map Markdown file, and keep a gallery of them.")
    ap.add_argument("input", nargs="?", help="the recap Markdown")
    ap.add_argument("output", nargs="?", help="write here instead of saving to the gallery")
    ap.add_argument("--repo", default="", help="repository name, e.g. owner/name")
    ap.add_argument("--ref", default="", help="what was mapped, e.g. 'PR #215', a branch, a range")
    ap.add_argument("--pr", default="", help="pull request URL to link from the page")
    ap.add_argument("--home", default="", help="gallery directory (default $REVIEW_MAP_HOME or ~/.review-map)")
    ap.add_argument("--shape", action="append", default=[], metavar="SVG",
                    help="a figure from system-map's `map.py svg`, shown under 'Shape of the change'; repeatable")
    ap.add_argument("--gallery", action="store_true", help="only rebuild the gallery index")
    args = ap.parse_args()

    home = home_dir(args.home)
    if args.gallery:
        if args.input:
            ap.error("--gallery takes no input file")
        os.umask(0o077)
        home.mkdir(parents=True, exist_ok=True)
        index, n, skipped = build_gallery(home)
        print(f"gallery: {index} ({n} maps{f', {skipped} skipped' if skipped else ''})")
        return
    if not args.input:
        ap.error("an input Markdown file is required")

    src = pathlib.Path(args.input)
    md = src.read_text(encoding="utf-8")
    if args.output:
        page, _ = render_report(md, args.repo, args.ref, args.pr, in_gallery=False, shapes=args.shape)
        pathlib.Path(args.output).write_text(page, encoding="utf-8")
        print(f"report: {args.output}")
        return

    # Pages hold source code: everything under HOME is private to the user.
    os.umask(0o077)
    reports_dir = home / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    page, meta = render_report(md, args.repo, args.ref, args.pr, in_gallery=True, shapes=args.shape)
    stem = f"{meta['created'][:10]}-{slugify(src.stem)}"
    dst = reports_dir / f"{stem}.html"
    dst.write_text(page, encoding="utf-8")
    (reports_dir / f"{stem}.md").write_text(md, encoding="utf-8")
    index, n, _ = build_gallery(home)
    print(f"report: {dst}")
    print(f"markdown: {reports_dir / (stem + '.md')}")
    print(f"gallery: {index} ({n} maps)")


if __name__ == "__main__":
    main()

"""Build the static errata website from the data, for GitHub Pages.

    uv run python site/build_site.py --out _site [--data DIR] [--base-url URL] [--no-history]

Writes one page per chip group (``<vendor>/<family>/<group>.html``) with
every erratum of that group, an index page that lists the groups, and
``chips.json`` with the page of each group. From the git history
(``changes.py``) it also writes the release notes (``changes.html``) and
Atom feeds of the data changes: ``feeds/all.atom``, one per vendor
(``feeds/<vendor>.atom``) and one per family (``feeds/<vendor>/<family>.atom``). Every value is HTML-escaped;
the pages load no script or style from another site. Reference-only records
show their facts and a link to the vendor document, as in the server.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from mcu_errata_mcp.core import ChipInfo, ErrataDataset, ErrataRecord, load_dataset

HERE = Path(__file__).resolve().parent
REPO_URL = "https://github.com/BLogic-Microelectronic/mcu-errata-mcp"
BASE_URL = "https://blogic-microelectronic.github.io/mcu-errata-mcp/"
NOTES_LIMIT = 100  # changes on the release-notes page
FEED_LIMIT = 50  # entries per feed
IDS_LIMIT = 40  # errata ids listed per family and kind of change
FAMILIES_LIMIT = 30  # families listed per change

VENDOR_NAMES = {
    "espressif": "Espressif",
    "nordic": "Nordic Semiconductor",
    "nxp": "NXP",
    "raspberrypi": "Raspberry Pi",
    "arm": "Arm",
    "st": "STMicroelectronics",
    "ti": "Texas Instruments",
}

DETECTABILITY = {
    "static": "static: visible in the code",
    "revision_check": "revision check: depends on the silicon revision",
    "runtime_only": "runtime only: shows only while running",
    "documentation_only": "documentation only",
}


def e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "group"


def group_pages(ds: ErrataDataset) -> dict[str, str]:
    """Chip key -> page path, stable for a given data set."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for chip in sorted(ds.chips(), key=lambda c: c.key):
        base = f"{chip.vendor}/{chip.family}/{_slug(chip.part_numbers[0])}"
        path, n = f"{base}.html", 2
        while path in used:
            path, n = f"{base}-{n}.html", n + 1
        used.add(path)
        out[chip.key] = path
    return out


def _licence(vendor: str) -> str:
    if vendor == "espressif":
        return (
            'Espressif records: <a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>, '
            "summarised from Espressif's CC BY-SA 4.0 errata documents."
        )
    return 'Data: <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.'


def page(title: str, body: str, *, depth: int, vendor: str | None = None, description: str | None = None) -> str:
    root = "../" * depth
    licence = _licence(vendor) if vendor else _licence("")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} · mcu-errata-mcp</title>
{f'<meta name="description" content="{e(description)}">' if description else ""}
<link rel="stylesheet" href="{root}style.css">
</head>
<body>
<header><a href="{root}index.html">mcu-errata-mcp</a> · silicon errata for microcontrollers ·
<a href="{root}search.html">search</a> · <a href="{root}changes.html">release notes</a></header>
<main>
{body}
</main>
<footer>
<p>Summaries in our own words, with the vendor document cited on every erratum. Always check the
cited document for the final word. {licence} Code and site:
<a href="{REPO_URL}">{REPO_URL.removeprefix("https://")}</a> (Apache-2.0).</p>
</footer>
</body>
</html>
"""


def _revisions(chip: ChipInfo) -> str:
    m = chip.revision_map
    rows = []
    for r in m.revisions:
        values = ", ".join(r.id_values()) or "not stated"
        aliases = f" ({', '.join(r.aliases)})" if r.aliases else ""
        rows.append(f"<tr><td>{e(r.name)}{e(aliases)}</td><td><code>{e(values)}</code></td></tr>")
    where = f"{m.id_source.location}, {m.id_source.field}"
    return (
        f"<p>Silicon revision: read <strong>{e(where)}</strong>.</p>"
        f"<table class=\"revs\"><thead><tr><th>Revision</th><th>Value read</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _source(r: ErrataRecord) -> str:
    s = r.source
    cite = s.citation()
    return f'<a href="{e(s.url)}">{e(cite)}</a>'


def _record(r: ErrataRecord) -> str:
    facts = [
        ("Peripheral", r.peripheral),
        ("Affected revisions", ", ".join(r.affected_silicon_revisions) or "none listed"),
        ("Fixed in", r.fixed_in_revision or "not fixed"),
        ("Detectability", DETECTABILITY.get(r.detectability.value, r.detectability.value)),
    ]
    if r.impact is not None:
        facts.append(("Impact", r.impact.value.replace("_", " ")))
    if r.vendor_ref:
        facts.append(("Vendor number", r.vendor_ref))
    if r.partially_affected_revisions:
        facts.append(("Only some batches of", ", ".join(r.partially_affected_revisions)))
    dl = "".join(f"<dt>{e(k)}</dt><dd>{e(v)}</dd>" for k, v in facts)
    parts = [f'<dl class="facts">{dl}</dl>']
    if r.reference_only:
        parts.append(
            "<p class=\"ref\">Reference-only record: the vendor's terms do not allow a summary here. "
            f"Read the erratum in {_source(r)}.</p>"
        )
    else:
        parts.append(f"<p>{e(r.description_summary)}</p>")
        if r.trigger_conditions:
            items = "".join(f"<li>{e(t)}</li>" for t in r.trigger_conditions)
            parts.append(f"<h4>When it happens</h4><ul>{items}</ul>")
        w = r.workaround
        parts.append(f"<h4>Workaround ({e(w.status.value)})</h4>")
        if w.summary:
            parts.append(f"<p>{e(w.summary)}</p>")
        if w.steps:
            parts.append("<ol>" + "".join(f"<li>{e(s)}</li>" for s in w.steps) + "</ol>")
        if w.handled_by:
            items = []
            for h in w.handled_by:
                text = h.component + (f" {h.since} and later" if h.since else "")
                if h.symbol_or_file and h.source_url:
                    text_html = f'{e(text)}: <a href="{e(h.source_url)}">{e(h.symbol_or_file)}</a>'
                else:
                    text_html = e(text)
                if h.note:
                    text_html += f" ({e(h.note)})"
                items.append(f"<li>{text_html}</li>")
            parts.append(f"<p>Already applied by:</p><ul>{''.join(items)}</ul>")
        parts.append(f"<p class=\"src\">Source: {_source(r)}</p>")
    if r.unverified_fields:
        parts.append(f"<p class=\"unv\">Not yet confirmed from the document: {e(', '.join(r.unverified_fields))}.</p>")
    search = " ".join([r.id, r.title, r.peripheral, r.vendor_ref or ""]).lower()
    return (
        f'<details class="erratum" id="{e(r.id)}" data-search="{e(search)}" data-peripheral="{e(r.peripheral)}">'
        f"<summary><span class=\"per\">{e(r.peripheral)}</span> {e(r.title)}</summary>"
        f"{''.join(parts)}<p class=\"id\"><a href=\"#{e(r.id)}\">#</a> <code>{e(r.id)}</code></p></details>"
    )


FILTER_JS = """<script>
(function () {
  var box = document.getElementById("filter"), sel = document.getElementById("peripheral");
  var items = document.querySelectorAll("details.erratum"), count = document.getElementById("count");
  function run() {
    var words = box.value.toLowerCase().split(/\\s+/).filter(Boolean), p = sel.value, shown = 0;
    items.forEach(function (d) {
      var ok = (!p || d.dataset.peripheral === p) &&
        words.every(function (w) { return d.dataset.search.indexOf(w) >= 0; });
      d.hidden = !ok; if (ok) shown++;
    });
    count.textContent = shown + " of " + items.length;
  }
  box.addEventListener("input", run); sel.addEventListener("change", run);
  if (location.hash) { var t = document.getElementById(location.hash.slice(1)); if (t) t.open = true; }
  run();
})();
</script>"""


def chip_page(ds: ErrataDataset, chip: ChipInfo) -> str:
    records = ds.records_for_chip(chip)
    peripherals = sorted({r.peripheral for r in records})
    options = "".join(f'<option value="{e(p)}">{e(p)}</option>' for p in peripherals)
    vendor = VENDOR_NAMES.get(chip.vendor, chip.vendor)
    parts = ", ".join(chip.part_numbers)
    body = [
        f"<h1>{e(parts)}</h1>",
        f"<p>{e(vendor)} · family <code>{e(chip.family)}</code> · {len(records)} errata · "
        f"revision data from {_map_source(chip)}</p>",
        _revisions(chip),
        "<h2>Errata</h2>",
        '<p class="tools"><input id="filter" type="search" placeholder="Filter by words or id" aria-label="Filter">'
        f' <select id="peripheral" aria-label="Peripheral"><option value="">all peripherals</option>{options}</select>'
        ' <span id="count"></span></p>',
        "".join(_record(r) for r in records),
        FILTER_JS,
    ]
    title, description = chip_title(chip, len(records), any(r.reference_only for r in records))
    return page(title, "\n".join(body), depth=2, vendor=chip.vendor, description=description)


def _short_parts(chip: ChipInfo) -> str:
    """The group's part numbers for a title: all of them, or the first three and a count."""
    parts = list(chip.part_numbers)
    text = ", ".join(parts)
    if len(text) <= 60:
        return text
    return ", ".join(parts[:3]) + f" and {len(parts) - 3} more"


def chip_title(chip: ChipInfo, count: int, reference_only: bool) -> tuple[str, str]:
    """Page title and meta description, worded for search engines (plan 2.1)."""
    parts = _short_parts(chip)
    vendor = VENDOR_NAMES.get(chip.vendor, chip.vendor)
    if reference_only:
        return (
            f"{parts} silicon errata",
            f"{count} {vendor} silicon errata for {parts}: erratum ids, affected revisions and links to the vendor document.",
        )
    return (
        f"{parts} silicon errata and workarounds",
        f"{count} {vendor} silicon errata for {parts}, each with its trigger conditions, workaround and the vendor document.",
    )


def _map_source(chip: ChipInfo) -> str:
    s = chip.revision_map.source
    return f'<a href="{e(s.url)}">{e(s.citation())}</a>'


def index_page(ds: ErrataDataset, pages: dict[str, str]) -> str:
    by_vendor: dict[str, list[ChipInfo]] = defaultdict(list)
    for chip in ds.chips():
        by_vendor[chip.vendor].append(chip)
    total = len(ds.records)
    body = [
        "<h1>Silicon errata for microcontrollers</h1>",
        f"<p>{total:,} errata for {len(ds.chips())} chip groups from {len(by_vendor)} manufacturers, "
        "each summarised from the vendor's errata document and linked to it. The same data is served to "
        f'coding agents by the <a href="{REPO_URL}">mcu-errata-mcp</a> MCP server.</p>',
        '<p class="tools"><input id="chipfilter" type="search" placeholder="Find a chip, e.g. STM32F407 or nRF52840"'
        ' aria-label="Find a chip"></p>',
    ]
    for vendor in sorted(by_vendor, key=lambda v: VENDOR_NAMES.get(v, v)):
        rows = []
        for chip in sorted(by_vendor[vendor], key=lambda c: (c.family, c.key)):
            parts = ", ".join(chip.part_numbers)
            shown = parts if len(parts) <= 90 else parts[:87] + "..."
            rows.append(
                f'<tr data-search="{e(parts.lower())}"><td><a href="{e(pages[chip.key])}">{e(shown)}</a></td>'
                f"<td>{e(chip.family)}</td><td class=\"n\">{chip.errata_count}</td></tr>"
            )
        body.append(
            f"<h2>{e(VENDOR_NAMES.get(vendor, vendor))}</h2>"
            "<table class=\"chips\"><thead><tr><th>Parts</th><th>Family</th><th>Errata</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    body.append(
        """<script>
(function () {
  var box = document.getElementById("chipfilter"), rows = document.querySelectorAll("table.chips tr[data-search]");
  box.addEventListener("input", function () {
    var q = box.value.toLowerCase().replace(/\\s+/g, "");
    rows.forEach(function (r) { r.hidden = q && r.dataset.search.replace(/\\s+/g, "").indexOf(q) < 0; });
  });
})();
</script>"""
    )
    return page(
        "Silicon errata for microcontrollers",
        "\n".join(body),
        depth=0,
        description=f"{total:,} silicon errata of microcontrollers, with workarounds and the vendor documents, also served to coding agents over MCP.",
    )


SEARCH_JS = """<script>
(function () {
  var box = document.getElementById("q"), out = document.getElementById("results"), count = document.getElementById("count");
  var data = null, LIMIT = 100;
  function esc(t) { return t.replace(/[&<>"]/g, function (c) { return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]; }); }
  function run() {
    if (!data) return;
    var words = box.value.toLowerCase().split(/\\s+/).filter(Boolean), hits = [];
    if (words.length) {
      for (var i = 0; i < data.errata.length && hits.length <= LIMIT; i++) {
        var r = data.errata[i], text = r[5];
        if (words.every(function (w) { return text.indexOf(w) >= 0; })) hits.push(r);
      }
    }
    count.textContent = words.length ? (hits.length > LIMIT ? "more than " + LIMIT + " matches, first " + LIMIT + " shown" : hits.length + " matches") : "";
    out.innerHTML = hits.slice(0, LIMIT).map(function (r) {
      var g = data.groups[r[2]];
      return '<li><a href="' + esc(g[0]) + "#" + esc(r[0]) + '">' + esc(r[1]) + "</a> <span class=\\"per\\">" + esc(r[3]) +
        "</span><br><code>" + esc(r[0]) + "</code> · " + esc(g[1]) + "</li>";
    }).join("");
  }
  fetch("search.json").then(function (r) { return r.json(); }).then(function (d) {
    d.errata.forEach(function (r) { r.push([r[0], r[1], r[3], r[4], d.groups[r[2]][1]].join(" ").toLowerCase()); });
    data = d; run();
  });
  box.addEventListener("input", run);
  var q = new URLSearchParams(location.search).get("q"); if (q) box.value = q;
})();
</script>"""


def search_data(ds: ErrataDataset, pages: dict[str, str]) -> dict:
    """search.json: chip groups as [page, parts] and errata as [id, title, group, peripheral, vendor number]."""
    groups: list[list[str]] = []
    errata: list[list] = []
    seen: set[str] = set()
    for chip in sorted(ds.chips(), key=lambda c: c.key):
        index = len(groups)
        groups.append([pages[chip.key], ", ".join(chip.part_numbers)])
        for r in ds.records_for_chip(chip):
            if r.id in seen:
                continue
            seen.add(r.id)
            errata.append([r.id, r.title, index, r.peripheral, r.vendor_ref or ""])
    return {"groups": groups, "errata": errata}


def search_page() -> str:
    body = [
        "<h1>Search the silicon errata</h1>",
        "<p>Find an erratum by words of its title, its id, the vendor's own number (<code>838869</code>, "
        "<code>GPIO-3.14</code>), a peripheral or a part number. Every word must match.</p>",
        '<p class="tools"><input id="q" type="search" placeholder="e.g. STM32F407 i2c, TWAI bus-off, 838869" '
        'aria-label="Search" autofocus> <span id="count"></span></p>',
        '<ol id="results"></ol>',
        SEARCH_JS,
    ]
    return page(
        "Search silicon errata",
        "\n".join(body),
        depth=0,
        description="Search the silicon errata of STM32, ESP32, nRF, MSP430, LPC and other microcontrollers by chip, peripheral or erratum id.",
    )


def _id_pages(ds: ErrataDataset, pages: dict[str, str]) -> dict[str, str]:
    """Errata id -> the first group page that lists it."""
    out: dict[str, str] = {}
    for chip in sorted(ds.chips(), key=lambda c: c.key):
        for r in ds.records_for_chip(chip):
            out.setdefault(r.id, pages[chip.key])
    return out


def _change_html(c, id_pages: dict[str, str], root: str, *, ids: bool = True) -> str:
    """One change as HTML: title, date, PR, and per family the counts (and, with ``ids``, the errata ids)."""
    pr = f' · <a href="{REPO_URL}/pull/{c.pr}">#{c.pr}</a>' if c.pr else ""
    parts = [f"<p><strong>{e(c.title)}</strong><br>{e(c.date[:10])}{pr}</p><ul>"]
    for f in c.families[:FAMILIES_LIMIT]:
        counts = ", ".join(
            f"{len(ids)} {word}" for word, ids in (("added", f.added), ("changed", f.changed), ("removed", f.removed)) if ids
        )
        name = f"{VENDOR_NAMES.get(f.vendor, f.vendor)} {f.family}"
        if not ids:
            parts.append(f"<li>{e(name)}: {e(counts)}</li>")
            continue
        lists = []
        for word, found in (("Added", f.added), ("Changed", f.changed), ("Removed", f.removed)):
            if not found:
                continue
            links = ", ".join(
                f'<a href="{e(root + id_pages[i])}#{e(i)}">{e(i)}</a>' if i in id_pages else f"<code>{e(i)}</code>"
                for i in found[:IDS_LIMIT]
            )
            more = f" and {len(found) - IDS_LIMIT} more" if len(found) > IDS_LIMIT else ""
            lists.append(f"<p>{word}: {links}{more}</p>")
        parts.append(f"<li><details><summary>{e(name)}: {e(counts)}</summary>{''.join(lists)}</details></li>")
    if len(c.families) > FAMILIES_LIMIT:
        rest = c.families[FAMILIES_LIMIT:]
        n = sum(f.total for f in rest)
        parts.append(f"<li>{len(rest)} more families, {n} errata in all</li>")
    parts.append("</ul>")
    return "".join(parts)


@dataclass
class DocCheck:
    """One document that a weekly freshness check found changed or could not read."""

    vendor: str
    checked_at: str
    document_id: str
    status: str  # "differs" or "error"

    @property
    def anchor(self) -> str:
        return f"check-{self.vendor}"

    @property
    def title(self) -> str:
        vendor = VENDOR_NAMES.get(self.vendor, self.vendor)
        if self.status == "differs":
            return f"{self.document_id}: the {vendor} document no longer matches the data"
        return f"{self.document_id}: the {vendor} document could not be read"


def load_checks(folder: Path | None) -> tuple[list[dict], list[DocCheck]]:
    """The freshness reports in ``folder`` (importers/freshness_report.py): reports, and the documents to flag."""
    reports: list[dict] = []
    flagged: list[DocCheck] = []
    if folder is None or not folder.is_dir():
        return reports, flagged
    for path in sorted(folder.rglob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            vendor, checked_at, docs = str(report["vendor"]), str(report["checked_at"]), list(report["documents"])
        except (ValueError, KeyError, TypeError):
            print(f"skipping {path}: not a freshness report", file=sys.stderr)
            continue
        if not re.fullmatch(r"[a-z0-9]+", vendor) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", checked_at):
            print(f"skipping {path}: bad vendor or date", file=sys.stderr)
            continue
        reports.append(report)
        docs = [d for d in docs if re.fullmatch(r"[A-Za-z0-9._-]{1,40}", str(d.get("document_id", "")))]
        report["documents"] = docs
        for d in docs:
            if d.get("status") in ("differs", "error"):
                flagged.append(DocCheck(vendor, checked_at, str(d["document_id"]), d["status"]))
    reports.sort(key=lambda r: r["vendor"])
    return reports, flagged


def _checks_html(reports: list[dict]) -> str:
    if not reports:
        return ""
    items = []
    for r in reports:
        docs = r["documents"]
        differ = [d["document_id"] for d in docs if d["status"] == "differs"]
        unread = [d["document_id"] for d in docs if d["status"] == "error"]
        text = f"{VENDOR_NAMES.get(r['vendor'], r['vendor'])}: {len(docs)} documents checked on {r['checked_at'][:10]}"
        if differ:
            verb = "no longer matches" if len(differ) == 1 else "no longer match"
            text += f"; {len(differ)} {verb} the data ({', '.join(differ)})"
        else:
            text += "; all match the data"
        if unread:
            text += f"; {len(unread)} could not be read ({', '.join(unread)})"
        items.append(f'<li id="check-{e(r["vendor"])}">{e(text)}.</li>')
    return (
        "<h2>Document checks</h2><p>Each week the vendors' current errata documents are compared with the "
        "data: their revision and the errata they list. A document that no longer matches is read by a "
        "person, who updates the records.</p><ul>" + "".join(items) + "</ul>"
    )


def notes_page(changes_: list, id_pages: dict[str, str], reports: list[dict] | None = None) -> str:
    body = [
        "<h1>Release notes</h1>",
        "<p>What changed in the errata data, newest first: each merged change, the errata added, changed and "
        f'removed in each family, and its pull request. Atom feeds: <a href="feeds/all.atom">all changes</a>, '
        "and one per manufacturer and per family under <code>feeds/</code>. The feeds also carry the vendor "
        "documents that the weekly checks found changed.</p>",
        _checks_html(reports or []),
    ]
    for c in changes_[:NOTES_LIMIT]:
        body.append(f'<section class="change" id="{e(c.commit[:12])}">{_change_html(c, id_pages, "")}</section>')
    return page("Release notes", "\n".join(body), depth=0)


def atom(
    title: str, path: str, changes_: list, id_pages: dict[str, str], base: str, checks: list[DocCheck] | None = None
) -> str:
    dated = []
    for c in changes_[:FEED_LIMIT]:
        link = f"{base}changes.html#{c.commit[:12]}"
        dated.append(
            (
                c.date,
                "<entry>"
                f"<id>{e(link)}</id><title>{e(c.title)}</title><updated>{e(c.date)}</updated>"
                f'<link href="{e(link)}"/>'
                f'<content type="html">{e(_change_html(c, id_pages, base, ids=False))}</content>'
                "</entry>",
            )
        )
    for k in checks or []:
        link = f"{base}changes.html#{k.anchor}"
        note = (
            "The weekly check found that the vendor's current document differs from the records that cite it "
            "(a new revision, or errata added or removed). The records stay as they are until a person reads it."
            if k.status == "differs"
            else "The weekly check could not read the vendor's current document."
        )
        dated.append(
            (
                k.checked_at,
                "<entry>"
                f"<id>{e(f'{base}checks/{k.vendor}/{k.document_id}/{k.checked_at[:10]}')}</id>"
                f"<title>{e(k.title)}</title><updated>{e(k.checked_at)}</updated>"
                f'<link href="{e(link)}"/><content type="html">{e("<p>" + note + "</p>")}</content>'
                "</entry>",
            )
        )
    dated.sort(key=lambda d: _utc(d[0]), reverse=True)
    dated = dated[:FEED_LIMIT]
    entries = [x for _, x in dated]
    updated = dated[0][0] if dated else "1970-01-01T00:00:00Z"
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        f"<title>{e(title)}</title><id>{e(base + path)}</id>"
        f'<link rel="self" href="{e(base + path)}"/><link href="{e(base)}changes.html"/>'
        f"<updated>{e(updated)}</updated><author><name>mcu-errata-mcp</name></author>"
        + "".join(entries)
        + "</feed>\n"
    )


def _utc(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(timezone.utc)


def _only(changes_: list, vendor: str, family: str | None = None) -> list:
    from dataclasses import replace

    out = []
    for c in changes_:
        fams = [f for f in c.families if f.vendor == vendor and (family is None or f.family == family)]
        if fams:
            out.append(replace(c, families=fams))
    return out


def write_history(
    ds: ErrataDataset,
    out: Path,
    pages: dict[str, str],
    changes_: list,
    base: str,
    reports: list[dict] | None = None,
    checks: list[DocCheck] | None = None,
) -> int:
    """Write changes.html and the Atom feeds; returns the number of feeds."""
    checks = checks or []
    id_pages = _id_pages(ds, pages)
    (out / "changes.html").write_text(notes_page(changes_, id_pages, reports), encoding="utf-8")
    feeds = {"feeds/all.atom": ("mcu-errata-mcp: all data changes", changes_, checks)}
    for vendor in sorted({f.vendor for c in changes_ for f in c.families} | {k.vendor for k in checks}):
        feeds[f"feeds/{vendor}.atom"] = (
            f"mcu-errata-mcp: {VENDOR_NAMES.get(vendor, vendor)} errata changes",
            _only(changes_, vendor),
            [k for k in checks if k.vendor == vendor],
        )
    for vendor, family in sorted({(f.vendor, f.family) for c in changes_ for f in c.families}):
        feeds[f"feeds/{vendor}/{family}.atom"] = (
            f"mcu-errata-mcp: {VENDOR_NAMES.get(vendor, vendor)} {family} errata changes",
            _only(changes_, vendor, family),
            [],
        )
    for path, (title, items, flagged) in feeds.items():
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(atom(title, path, items, id_pages, base, flagged), encoding="utf-8")
    return len(feeds)


def build(ds: ErrataDataset, out: Path) -> dict[str, str]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copy(HERE / "style.css", out / "style.css")
    (out / ".nojekyll").write_text("")
    pages = group_pages(ds)
    for chip in ds.chips():
        target = out / pages[chip.key]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(chip_page(ds, chip), encoding="utf-8")
    (out / "index.html").write_text(index_page(ds, pages), encoding="utf-8")
    (out / "search.html").write_text(search_page(), encoding="utf-8")
    (out / "search.json").write_text(
        json.dumps(search_data(ds, pages), separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
    )
    (out / "chips.json").write_text(
        json.dumps({k: pages[k] for k in sorted(pages)}, indent=0), encoding="utf-8"
    )
    return pages


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--out", type=Path, default=Path("_site"))
    ap.add_argument("--data", type=Path, default=None)
    ap.add_argument("--base-url", default=BASE_URL, help="absolute URL the site is served at (for the feeds)")
    ap.add_argument("--no-history", action="store_true", help="skip the release notes and feeds")
    ap.add_argument("--freshness", type=Path, default=None, help="folder of freshness-check JSON reports for the feeds")
    args = ap.parse_args(list(argv) if argv is not None else None)
    ds = load_dataset(args.data)
    pages = build(ds, args.out)
    feeds = 0
    if not args.no_history:
        sys.path.insert(0, str(HERE))
        from changes import changes as read_changes

        base = args.base_url if args.base_url.endswith("/") else args.base_url + "/"
        reports, checks = load_checks(args.freshness)
        feeds = write_history(ds, args.out, pages, read_changes(HERE.parent), base, reports, checks)
    size = sum(p.stat().st_size for p in args.out.rglob("*") if p.is_file())
    print(f"{len(pages)} chip pages, {feeds} feeds, {size / 1e6:.1f} MB in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

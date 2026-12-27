# Errata website

The site is published at <https://blogic-microelectronic.github.io/mcu-errata-mcp/>, rebuilt and deployed to GitHub
Pages by `.github/workflows/site.yml` on every change to `main`.

`build_site.py` turns the data into a static website: an index of every chip
group and one page per group with each erratum (facts, description,
workaround steps, software that already applies it, and the cited vendor
document). Reference-only records show their facts and the link to the vendor
document only, as the MCP server does.

```sh
uv run python site/build_site.py --out _site   # writes _site/, about 40 MB
python3 -m http.server -d _site 8000            # -d: folder to serve; 8000: port
```

`search.html` searches every erratum in the browser: it loads `search.json`
(each erratum's id, title, peripheral, vendor number and chip group, about
3 MB) and lists the first 100 that match all the words typed. Page titles are
worded for search engines ("STM32F405xx, ... silicon errata and
workarounds"; "silicon errata" alone for reference-only groups), each with a
meta description.

The pages need no server-side code and load nothing from other sites. Each
erratum has an anchor (`<group page>#<errata id>`), and `chips.json` maps each
chip group key to its page.

## Release notes and feeds

`changes.py` reads the repository's own git history: for each merged change
on `main` that touches `data/`, it compares every changed errata file with
the version before and lists the errata ids added, changed and removed in
each family. From that the build writes:

| File | Holds |
| --- | --- |
| `changes.html` | the release notes: the last 100 changes, each with its pull request and, per family, the ids (linked to their pages) |
| `feeds/all.atom` | an Atom feed of the last 50 changes |
| `feeds/<vendor>.atom` | the same for one manufacturer, e.g. `feeds/st.atom` |
| `feeds/<vendor>/<family>.atom` | the same for one family, e.g. `feeds/nordic/nrf52.atom` |

A feed entry gives the counts per family and links to its release-notes
entry. `--no-history` skips this part (for a checkout without history);
`--base-url` sets the absolute address the feeds link to.

## Publishing

`.github/workflows/site.yml` builds the site on every pull request and push.
It publishes to GitHub Pages from `main` only once the repository is set up for
it, which a maintainer does once:

```sh
# Pages source "GitHub Actions" (build_type=workflow) instead of a branch.
gh api -X POST repos/BLogic-Microelectronic/mcu-errata-mcp/pages -f build_type=workflow
# Repository variable the deploy job checks before publishing.
gh variable set SITE_DEPLOY --body true --repo BLogic-Microelectronic/mcu-errata-mcp
```

The site is then at `https://blogic-microelectronic.github.io/mcu-errata-mcp/`.

## Document checks in the feeds

The weekly ST, TI and Nordic document checks (`importers/*/…_freshness.py
--report FILE`) write a JSON report: each cited document's id and whether it
still matches the data. The site workflow runs again after each check,
downloads the latest reports and builds with `--freshness DIR`: the release
notes page lists the last check per manufacturer, and a document that no
longer matches, or could not be read, becomes an entry in `feeds/all.atom`
and that manufacturer's feed. Nothing read from the vendor's document goes
into a report.

## Release notes of a release

`site/release_notes.py --since <previous tag> --until <tag>` prints an
"Errata changed in this release" section: per family, the errata added,
changed and removed, with their pull requests.
`.github/workflows/release-notes.yml` appends it to the notes of each
published release, replacing an earlier copy.

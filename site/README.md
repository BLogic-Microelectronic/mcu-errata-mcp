# Errata website

`build_site.py` turns the data into a static website: an index of every chip
group and one page per group with each erratum (facts, description,
workaround steps, software that already applies it, and the cited vendor
document). Reference-only records show their facts and the link to the vendor
document only, as the MCP server does.

```sh
uv run python site/build_site.py --out _site   # writes _site/, about 40 MB
python3 -m http.server -d _site 8000            # -d: folder to serve; 8000: port
```

The pages need no server-side code and load nothing from other sites. Each
erratum has an anchor (`<group page>#<errata id>`), and `chips.json` maps each
chip group key to its page.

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

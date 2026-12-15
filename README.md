# sitegraph

`sitegraph` is the generic producer of `SitePackage` artifacts for
static and semi-static websites.

Its production flow is intentionally one-way:

```text
SiteDefinition
  → fetch
  → discover
  → classify
  → extract
  → SitePackage
```

The repository owns two boundary objects:

- `SiteDefinition`: one site's identity and crawl configuration.
- `SitePackage`: discovered navigation, sections, list/detail pages,
  attachment metadata, links, edges, and factual crawl diagnostics, as plain
  JSON and JSONL files.

It does not contain site-instance adapters, search logic, completeness
governance, or data for a particular organization. Network retries may repeat
the same request; they do not alter extraction semantics.

## Install and test

```powershell
uv venv
uv pip install -e ".[dev]"
uv run pytest -q
uv run python -m sitegraph.cli validate-config examples/sites/demo/site.yaml
uv run python -m sitegraph.cli crawl-site examples/sites/demo/site.yaml --dry-run
```

## Produce a SitePackage

```powershell
uv run python -m sitegraph.cli crawl-site path\to\site.yaml --out .local-data\site-package
```

Incremental crawling reuses an explicitly supplied current package:

```powershell
uv run python -m sitegraph.cli crawl-site path\to\site.yaml --out .local-data\site-package --incremental
```

Pass `refresh_details` to `crawl` for listed articles whose links may change in place. An incremental crawl rechecks matching entries beyond the usual recent items. This never adds a new crawl target or revisits withdrawn pages.

A section can declare `title_selector` and `date_selector` within each list link
and a page-level `next_selector`. This keeps publication dates separate from
dates in the headline. With `only_sections`, an incremental crawl revisits
just those declared lists and their articles. It preserves the rest of the
package, including navigation and other sections.

The package manifest contains the current format, start/end times, record
counts, and visible HTTP/parse/classification diagnostics. Generated packages
are disposable artifacts and should live outside source directories.

Site-specific APIs or browser behavior belong in the consuming instance
repository. Such a repository can implement the callable interface in
`sitegraph.plugin` and still emit the producer-owned `SitePackage`.

Cross-repository local orchestration must pass this repository path explicitly;
the generic crawler never locates or invokes an instance or search repository.

## Repository layout

- `src/sitegraph`: generic fetch/discovery/classification/extraction/package code
- `src/sitegraph/package_contract`: the producer-owned current `SitePackage` schemas
- `tests`: implementation-adjacent behavior and contract tests
- `examples`: generic fixtures only

Licensed under AGPL-3.0.

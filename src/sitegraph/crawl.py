from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

from .crawl_homepage import crawl_homepage
from .package import read_json, read_jsonl
from .crawl_pages import CrawlPageRunner
from .crawl_sections import discover_sections_from_homepage
from .crawl_state import CrawlState
from .fetch import FetchResult, fetch_html
from .model import SiteDefinition, SitePackage
from .util import normalize_url, now_iso


def crawl(
    definition: SiteDefinition,
    *,
    output_path: Path,
    incremental: bool = False,
    incremental_known_page_stop: int = 1,
    incremental_refresh_frontier: int = 3,
    refresh_details: Iterable[str] = (),
    only_sections: Iterable[str] | None = None,
    fetch_html_fn: Callable[..., FetchResult] = fetch_html,
) -> SitePackage:
    """An incremental section refresh retains the site's graph outside that scope.

    Only the declared lists and their articles are visited. A partial refresh
    cannot create a new package, discover new sections or follow inline lists.
    """
    incremental = incremental and output_path.exists()
    selected = None if only_sections is None else frozenset(only_sections)
    if selected is not None and (not selected or not incremental):
        raise ValueError("a section refresh requires selected sections and an existing package")
    base_url = definition.base_url
    config = definition.config

    detail_pages_by_url = (
        {
            normalize_url(record["url"], base_url): record
            for record in read_jsonl(output_path / "detail_pages.jsonl")
        }
        if incremental
        else {}
    )
    attachments_by_id = (
        {
            record["attachment_id"]: record
            for record in read_jsonl(output_path / "attachments.jsonl")
        }
        if incremental
        else {}
    )
    external_links_by_id = (
        {
            record["external_id"]: record
            for record in read_jsonl(output_path / "external_links.jsonl")
        }
        if incremental
        else {}
    )
    edges_by_id = (
        {
            record["edge_id"]: record
            for record in read_jsonl(output_path / "edges.jsonl")
        }
        if incremental
        else {}
    )
    list_pages_by_url = (
        {
            normalize_url(record["url"], base_url): record
            for record in read_jsonl(output_path / "list_pages.jsonl")
        }
        if incremental
        else {}
    )
    package = SitePackage(
        definition=definition,
        started_at=now_iso(),
        list_pages_by_url=list_pages_by_url,
        detail_pages_by_url=detail_pages_by_url,
        attachments_by_id=attachments_by_id,
        external_links_by_id=external_links_by_id,
        edges_by_id=edges_by_id,
    )
    state = CrawlState(
        cfg=config,
        package=package,
        timeout=int(config.get("crawl_policy", {}).get("timeout_seconds", 20)),
        incremental=incremental,
        # Every URL the previous package saw, including list items that point
        # off-site: a list page made only of these holds nothing new.
        initial_known_urls=(
            set(detail_pages_by_url)
            | set(list_pages_by_url)
            | {normalize_url(edge["to_url"], base_url) for edge in edges_by_id.values() if edge.get("to_url")}
        ),
        fetch_html_fn=fetch_html_fn,
    )
    if selected is not None:
        declared = {s["section_id"]: s for s in config["sections"] if s.get("crawlable", True)}
        package.sections = read_json(output_path / "sections.json", [])
        known = {s["section_id"] for s in package.sections}
        if not selected <= declared.keys() & known:
            raise ValueError("a requested section is not in both the definition and the existing package")
        package.nav_nodes = read_json(output_path / "nav_tree.json", None)["nodes"]
        package.homepage_modules = read_json(output_path / "homepage_modules.json", None)["modules"]
        for section in package.sections:
            if section["section_id"] in selected:
                section.update(declared[section["section_id"]])
    else:
        state.backfill_external_records_from_known_details()

        homepage = crawl_homepage(
            config,
            base_url=base_url,
            site_id=definition.id,
            state=state,
        )
        package.nav_nodes = homepage.nav_nodes
        package.homepage_modules = homepage.homepage_modules
        package.sections = discover_sections_from_homepage(
            config,
            base_url=base_url,
            site_id=definition.id,
            nav_nodes=package.nav_nodes,
            homepage_modules=package.homepage_modules,
            home_html=homepage.home_html,
        )
    page_runner = CrawlPageRunner(
        cfg=config,
        site_id=definition.id,
        base_url=base_url,
        state=state,
        sections=package.sections if selected is None else [],
        list_pages_by_url=package.list_pages_by_url,
        known_page_stop=max(1, incremental_known_page_stop),
        refresh_frontier=max(0, incremental_refresh_frontier),
        refresh_details=frozenset(normalize_url(url, base_url) for url in refresh_details),
    )
    if selected is None:
        package.sections.extend(page_runner.run())
    else:
        for section in package.sections:
            if section["section_id"] in selected:
                page_runner.crawl_list_section(section)
    return package

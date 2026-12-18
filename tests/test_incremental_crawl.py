from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from sitegraph import cli
from sitegraph.config import load_site_definition
from sitegraph.crawl import crawl
from sitegraph.package import write_site_package
from sitegraph.extract import discover_next_url, extract_list_items
from sitegraph.fetch import FetchResult


CONTENT = 'This body is long enough for the crawler to treat it as normal article content. ' * 5


def detail_html(title: str, date: str = '2026-05-02') -> str:
    return f'''
    <html>
      <body>
        <h1 class="arti_title">{title}</h1>
        <div>发布者：admin 发布时间：{date} 浏览次数：1</div>
        <div class="wp_articlecontent">
          {CONTENT}
          <a href="https://external.example.edu/system">External system</a>
        </div>
      </body>
    </html>
    '''


def list_html(items: list[tuple[str, str, str]], next_href: str | None = None) -> str:
    links = ''.join(
        f'<li><span>{date}</span><a href="{href}">{title}</a></li>'
        for title, href, date in items
    )
    next_link = f'<a href="{next_href}">下一页</a>' if next_href else ''
    return f'<html><body><div class="news_list list2"><ul>{links}</ul></div>{next_link}</body></html>'


def write_config(path: Path) -> None:
    path.write_text(
        '''
site:
  id: demo
  name: Demo
  base_url: https://demo.example.edu/
  domain: demo.example.edu
crawl_policy:
  timeout_seconds: 1
  max_pages_safety: 10
  auto_discover_sections_from_homepage: false
  external_link_policy: record_only
  attachment_policy: metadata_only
selectors:
  list:
    item_container: ".news_list.list2"
sections:
  - section_id: demo_notice
    site_id: demo
    name: Notices
    url: https://demo.example.edu/1/list.htm
    section_type: list
    nav_path: [Notices]
    crawlable: true
    business_tags: [notice]
    pagination:
      type: next_link
      max_pages_safety: 10
    item_container_selector: ".news_list.list2"
  - section_id: demo_landing
    site_id: demo
    name: Landing
    url: https://demo.example.edu/landing/list.htm
    section_type: list
    nav_path: [Landing]
    crawlable: true
    business_tags: [system]
    pagination:
      type: none
    item_container_selector: ".news_list.list2"
''',
        encoding='utf-8',
    )


def run_crawl(
    config: Path,
    out: Path,
    *,
    incremental: bool,
    refresh_frontier: int = 0,
) -> None:
    cli.crawl_site(
        argparse.Namespace(
            config=str(config),
            out=str(out),
            dry_run=False,
            incremental=incremental,
            incremental_known_page_stop=1,
            incremental_refresh_frontier=refresh_frontier,
        )
    )


def test_incremental_crawl_fetches_new_details_and_preserves_noop_files(tmp_path, monkeypatch):
    config = tmp_path / 'site.yaml'
    out = tmp_path / 'index'
    write_config(config)

    pages = {
        'https://demo.example.edu/': '<html><body>home</body></html>',
        'https://demo.example.edu/1/list.htm': list_html(
            [('Old notice A', '/2026/0502/c1a2/page.htm', '2026-05-02')],
            '/1/list2.htm',
        ),
        'https://demo.example.edu/1/list2.htm': list_html(
            [('Old notice B', '/2026/0501/c1a1/page.htm', '2026-05-01')],
            '/1/list3.htm',
        ),
        'https://demo.example.edu/1/list3.htm': list_html([], '/1/list4.htm'),
        'https://demo.example.edu/2026/0502/c1a2/page.htm': detail_html('Old notice A'),
        'https://demo.example.edu/2026/0501/c1a1/page.htm': detail_html('Old notice B', '2026-05-01'),
        'https://demo.example.edu/landing/list.htm': '''
            <html><body>
              <div class="wp_articlecontent">
                Landing system
                <a href="https://external.example.edu/landing-system">Landing system</a>
              </div>
            </body></html>
        ''',
    }
    counts: dict[str, int] = {}

    def fake_fetch(url: str, timeout: int = 20, verify: bool = True) -> FetchResult:
        counts[url] = counts.get(url, 0) + 1
        return FetchResult(url=url, final_url=url, status_code=200, text=pages[url])

    monkeypatch.setattr(cli, 'fetch_html', fake_fetch)

    run_crawl(config, out, incremental=False)
    assert counts['https://demo.example.edu/2026/0502/c1a2/page.htm'] == 1
    assert counts['https://demo.example.edu/2026/0501/c1a1/page.htm'] == 1
    assert counts['https://demo.example.edu/1/list3.htm'] == 1
    assert 'https://demo.example.edu/1/list4.htm' not in counts

    sections_path = out / 'sections.json'
    sections = json.loads(sections_path.read_text(encoding='utf-8'))
    sections.append({
        'section_id': 'demo_old_section',
        'site_id': 'demo',
        'name': 'Old archived section',
        'url': 'https://demo.example.edu/old/list.htm',
        'section_type': 'list',
        'nav_path': ['Old archived section'],
        'crawlable': True,
        'business_tags': ['notice'],
        'pagination': {'type': 'next_link'},
    })
    sections_path.write_text(json.dumps(sections, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (out / 'external_links.jsonl').write_text('', encoding='utf-8')

    pages['https://demo.example.edu/1/list.htm'] = list_html(
        [
            ('New notice C', '/2026/0503/c1a3/page.htm', '2026-05-03'),
            ('Old notice A', '/2026/0502/c1a2/page.htm', '2026-05-02'),
        ],
        '/1/list2.htm',
    )
    pages['https://demo.example.edu/2026/0503/c1a3/page.htm'] = detail_html('New notice C', '2026-05-03')
    counts.clear()

    run_crawl(config, out, incremental=True)
    assert counts['https://demo.example.edu/2026/0503/c1a3/page.htm'] == 1
    assert 'https://demo.example.edu/2026/0502/c1a2/page.htm' not in counts
    assert (out / 'detail_pages.jsonl').read_text(encoding='utf-8').count('New notice C') == 1
    assert 'demo_old_section' in (out / 'sections.json').read_text(encoding='utf-8')
    assert 'https://external.example.edu/landing-system' in (out / 'external_links.jsonl').read_text(encoding='utf-8')

    snapshot = {path.name: path.read_text(encoding='utf-8') for path in out.iterdir() if path.is_file()}
    counts.clear()
    run_crawl(config, out, incremental=True)

    assert 'https://demo.example.edu/2026/0503/c1a3/page.htm' not in counts
    assert {path.name: path.read_text(encoding='utf-8') for path in out.iterdir() if path.is_file()} == snapshot


def test_failed_refresh_preserves_last_observed_page_facts(tmp_path, monkeypatch):
    config = tmp_path / 'site.yaml'
    out = tmp_path / 'index'
    write_config(config)
    detail_url = 'https://demo.example.edu/2026/0502/c1a2/page.htm'
    pages = {
        'https://demo.example.edu/': '<html><body>home</body></html>',
        'https://demo.example.edu/1/list.htm': list_html(
            [('Old notice A', '/2026/0502/c1a2/page.htm', '2026-05-02')],
        ),
        detail_url: detail_html('Old notice A'),
        'https://demo.example.edu/landing/list.htm': '''
            <html><body>
              <div class="wp_articlecontent">Landing system</div>
            </body></html>
        ''',
    }
    fail_detail_refresh = False

    def fake_fetch(url: str, timeout: int = 20, verify: bool = True) -> FetchResult:
        if fail_detail_refresh and url == detail_url:
            return FetchResult(
                url=url,
                final_url=url,
                status_code=None,
                text='',
                error='intranet-only page is not reachable from this runner',
            )
        return FetchResult(url=url, final_url=url, status_code=200, text=pages[url])

    monkeypatch.setattr(cli, 'fetch_html', fake_fetch)
    run_crawl(config, out, incremental=False)
    original_details = (out / 'detail_pages.jsonl').read_text(encoding='utf-8')
    original_external = (out / 'external_links.jsonl').read_text(encoding='utf-8')

    fail_detail_refresh = True
    run_crawl(config, out, incremental=True, refresh_frontier=1)

    assert (out / 'detail_pages.jsonl').read_text(encoding='utf-8') == original_details
    assert (out / 'external_links.jsonl').read_text(encoding='utf-8') == original_external
    manifest = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
    assert any(
        error["phase"] == "detail"
        and error["url"] == detail_url
        and "intranet-only" in error["message"]
        for error in manifest["errors"]
    )


def test_incremental_stops_on_a_page_of_already_seen_external_links(tmp_path, monkeypatch):
    config = tmp_path / 'site.yaml'
    out = tmp_path / 'index'
    write_config(config)
    pages = {
        'https://demo.example.edu/': '<html><body>home</body></html>',
        'https://demo.example.edu/1/list.htm': list_html(
            [('Partner news', 'https://other.example.org/a', '2026-05-02')],
            '/1/list2.htm',
        ),
        'https://demo.example.edu/1/list2.htm': list_html(
            [('Partner report', 'https://other.example.org/b', '2026-05-01')],
        ),
        'https://demo.example.edu/landing/list.htm': '<html><body><div class="wp_articlecontent">Landing</div></body></html>',
    }
    counts: dict[str, int] = {}

    def fake_fetch(url: str, timeout: int = 20, verify: bool = True) -> FetchResult:
        counts[url] = counts.get(url, 0) + 1
        return FetchResult(url=url, final_url=url, status_code=200, text=pages[url])

    monkeypatch.setattr(cli, 'fetch_html', fake_fetch)
    run_crawl(config, out, incremental=False)
    assert counts['https://demo.example.edu/1/list2.htm'] == 1

    counts.clear()
    run_crawl(config, out, incremental=True)
    assert counts['https://demo.example.edu/1/list.htm'] == 1
    assert 'https://demo.example.edu/1/list2.htm' not in counts


def test_refresh_selected_details_beyond_the_list_frontier(tmp_path):
    config, out = tmp_path / 'site.yaml', tmp_path / 'package'
    write_config(config)
    definition = load_site_definition(config)
    base = definition.base_url
    listing = base + '1/list.htm'
    front = base + '2026/0502/c1a2/page.htm'
    older = base + '2026/0501/c1a1/page.htm'
    expired = base + '2026/0428/c1a0/page.htm'
    active = ('Front', front, '2026-05-02')
    pages = {
        base: '<body>Home</body>', base + 'landing/list.htm': list_html([]),
        listing: list_html([active, ('Older', older, '2026-05-01'), ('Expired', expired, '2026-04-28')]),
        front: detail_html('Front'), older: detail_html('Older'), expired: detail_html('Expired'),
    }
    calls = []

    def fetch(url, **_):
        calls.append(url)
        return FetchResult(url=url, final_url=url, status_code=200, text=pages[url])

    write_site_package(crawl(definition, output_path=out, fetch_html_fn=fetch), out, incremental=False)
    pages[listing] = list_html([active, ('Older', older, '2026-05-01')])
    pages[older] = detail_html('Revised').replace(CONTENT, CONTENT + '<a href="/new.xlsx">New.xlsx</a>')
    calls.clear()
    package = crawl(definition, output_path=out, incremental=True, incremental_refresh_frontier=1, fetch_html_fn=fetch,
                    refresh_details={front, older, expired, base + 'unknown', 'https://other.example.edu/'})
    assert calls.count(front) == calls.count(older) == 1
    assert expired not in calls
    assert package.detail_pages_by_url[older]['title'] == 'Revised'
    assert any(link['url'] == base + 'new.xlsx' for link in package.attachments_by_id.values())


def test_list_metadata_is_separate_from_academic_year_and_embedded_dates():
    base = 'https://demo.example.edu/'
    listing = base + '1/list.htm'
    html = ('<ul class="rows"><li><a href="/2026/0501/c1a1/page.htm">'
            '<b>2026-2027 term</b><time>2026-05-01</time></a></li></ul>')
    [item] = extract_list_items(html, listing, base, '.rows')
    assert item['date_text'] == '2026-05-01'
    [item] = extract_list_items(html.replace('term', '05-02'), listing, base, '.rows',
                                title_selector='b', date_selector='time')
    assert item['title'] == '2026-2027 05-02' and item['date_text'] == '2026-05-01'


def test_next_link_belongs_to_the_list_and_stops_at_the_last_page():
    base = 'https://demo.example.edu/'
    listing = base + '1/list.htm'
    page = '<a href="/2/list.htm">下一页</a><a class="next" href="list2.htm">Next</a>'
    assert discover_next_url(page, listing, base, 'a.next') == base + '1/list2.htm'
    last = page.replace('list2.htm', 'javascript:void(0);')
    assert discover_next_url(last, listing, base, 'a.next') is None


def test_selective_refresh_preserves_other_sections_without_visiting_them(tmp_path):
    config, out = tmp_path / 'site.yaml', tmp_path / 'package'
    write_config(config)
    definition = load_site_definition(config)
    base = definition.base_url
    listing, other = base + '1/list.htm', base + 'landing/list.htm'
    front, back = base + '2026/0502/c1a2/page.htm', base + '2026/0501/c1a1/page.htm'
    pages = {
        base: '<body>Home</body>', listing: list_html([('Front', front, '2026-05-02')]),
        other: list_html([('Back', back, '2026-05-01')]),
        front: detail_html('Front'), back: detail_html('Back'),
    }
    calls = []

    def fetch(url, **_):
        calls.append(url)
        return FetchResult(url, url, 200, pages[url])

    scope = {'demo_notice'}
    with pytest.raises(ValueError, match='existing package'):
        crawl(definition, output_path=out, incremental=True, only_sections=scope, fetch_html_fn=fetch)
    before = crawl(definition, output_path=out, fetch_html_fn=fetch)
    write_site_package(before, out, incremental=False)
    pages[front] = detail_html('Refreshed').replace(CONTENT, CONTENT + '<a href="/new/list.htm">More</a>')
    calls.clear()
    after = crawl(definition, output_path=out, incremental=True, only_sections=scope, fetch_html_fn=fetch)
    assert calls == [listing, front]
    assert after.detail_pages_by_url[front]['title'] == 'Refreshed'
    assert after.detail_pages_by_url[back] == before.detail_pages_by_url[back]
    assert after.list_pages_by_url[other] == before.list_pages_by_url[other]
    assert after.sections == before.sections
    assert after.nav_nodes == before.nav_nodes and after.homepage_modules == before.homepage_modules
    write_site_package(after, out, incremental=True)
    with pytest.raises(ValueError, match='requested section'):
        crawl(definition, output_path=out, incremental=True, only_sections={'missing'}, fetch_html_fn=fetch)


def test_only_declared_publication_stamp_can_fill_missing_detail_date(tmp_path):
    """A dated URL and dates inside article text are not publication evidence."""
    config = tmp_path / 'site.yaml'
    write_config(config)
    config.write_text(config.read_text().replace('  list:\n', '  list:\n    publication: {row_tag: li, date_selector: ".posted"}\n'), encoding='utf-8')
    site = load_site_definition(config)
    base = 'https://demo.example.edu'
    urls = [f'{base}/2026/1217/c1a{i}/page.htm' for i in range(1, 5)]
    def article(i):
        meta = '发布时间：2026-01-01' if i == 1 else '活动日期：2026-05-15'
        return f'<title>Title {i}</title><span>{meta}</span><div class="wp_articlecontent">{CONTENT}</div>'
    dates = ['2026-12-02', '2026-12-16', '2026-02-31', '']
    listings = ''.join(f'<li><span><a href="{u}">Title {i}</a></span><span class="posted">{dates[i]}</span></li>' for i, u in enumerate(urls))
    pages = {base+'/':'<p>Home</p>', base+'/1/list.htm':f'<div class="news_list list2">{listings}</div>', base+'/landing/list.htm':'<p>Empty</p>', **{u:article(i) for i,u in enumerate(urls)}}
    def fetch(url, **kwargs):
        return FetchResult(url=url, final_url=url, status_code=200, text=pages[url])
    p = crawl(site, output_path=tmp_path/'out', incremental=False, fetch_html_fn=fetch)
    assert [p.detail_pages_by_url[u]['published_at'] for u in urls] == ['2026-12-02','2026-01-01',None,None]

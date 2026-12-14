"""Legal notice and privacy page, links to it, audience measure (Cloudflare Web Analytics)."""

import re

import pytest
from test_demo_model import ROOT, needs_node, run_node

SITE = ROOT / "site"
ANALYTICS = (SITE / "app" / "analytics.mjs").as_uri()


@pytest.mark.parametrize("page", ["index.html", "modeles.html", "mentions.html", "train.html"])
def test_pages_link_the_legal_notice_and_style_their_classes(page):
    html = (SITE / page).read_text(encoding="utf-8")
    css = html[html.index("<style>") : html.index("</style>")]
    used = {c for attr in re.findall(r'class="([^"]+)"', html) for c in attr.split()}
    missing = sorted(c for c in used if not re.search(rf"\.{re.escape(c)}\b", css))
    assert not missing, f"classes without CSS rule: {missing}"
    assert page == "mentions.html" or 'href="mentions.html"' in html
    assert "Données SNCF Voyageurs, licence ODbL" in html or page == "mentions.html"


def test_legal_page_names_host_sources_and_what_is_stored():
    html = (SITE / "mentions.html").read_text(encoding="utf-8")
    for needed in (
        "Cloudflare, Inc., 101 Townsend St",  # host (LCEN)
        "Données SNCF Voyageurs, licence ODbL",  # ODbL attribution
        "présentement mises à disposition aux conditions de la « <a",  # Licence Mobilités 5.4
        "non affilié",
        "stockage local",  # recent trips in localStorage (ui.mjs)
        "transport.data.gouv.fr",  # live feeds fetched by the browser
        "Cloudflare Web Analytics",
        "Google Agenda",  # calendar link (ics.mjs): details sent to Google only on click
    ):
        assert needed in html, needed
    ui = (SITE / "app" / "ui.mjs").read_text(encoding="utf-8")
    assert ui.count("localStorage.setItem") == 1  # only the recent trips, as the page says


@needs_node
def test_audience_measure_is_off_without_token_and_added_once_with_one(tmp_path):
    out = run_node(
        f'import {{ startAnalytics, ANALYTICS_TOKEN, BEACON }} from "{ANALYTICS}";\n'
        """const added = [];
const doc = {
  head: { append: (el) => added.push(el) },
  querySelector: () => (added.length ? added[0] : null),
  createElement: () => ({ attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } }),
};
const off = startAnalytics(doc, "");
const first = startAnalytics(doc, "abc123");
const again = startAnalytics(doc, "abc123");
const out = { off, token: ANALYTICS_TOKEN, beacon: BEACON, src: first.src, type: first.type,
  config: JSON.parse(first.attrs["data-cf-beacon"]), again, added: added.length,
  noDoc: startAnalytics(undefined, "x") };""",
        {},
        tmp_path,
    )
    assert out["off"] is None and out["again"] is None and out["noDoc"] is None
    assert out["src"] == out["beacon"] == "https://static.cloudflareinsights.com/beacon.min.js"
    assert out["type"] == "module" and out["config"] == {"token": "abc123"} and out["added"] == 1
    assert re.fullmatch(r"[0-9A-Za-z]{16,64}|", out["token"])  # off, or the dashboard token

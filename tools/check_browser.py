"""Render the homepage and standalone charts with all HTTP(S) requests blocked."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urljoin
import argparse
import csv
import re

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".runtime" / "browser-checks"
CHARTS = ROOT / "projects" / "04-bike-sharing-interactive-visualization" / "charts"


HOMEPAGES = {
    "en": ("index.html", "Jiayu Yan | Business Analytics Portfolio"),
    "zh-CN": ("index.zh-CN.html", "闫佳玉｜商业分析作品集"),
}
VIEWPORTS = (1280, 768, 375, 320)
POLICIES = ("Persistence (baseline)", "Logistic, PM level only", "Logistic, today's data")


def alert_costs() -> dict[int, dict[str, float]]:
    """Load the committed rolling-origin cost sensitivity table as the reference."""
    table = next((ROOT / "projects").glob("05-*/outputs/15_pooled_cost_sensitivity.csv"))
    by_ratio: dict[int, dict[str, float]] = {}
    with table.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            by_ratio.setdefault(int(row["ratio"]), {})[row["rule"]] = float(row["cost_per_day"])
    return by_ratio


def check_homepage(page, language: str, label: str) -> None:
    """Check bilingual layout, all project targets and the data-backed decision panel."""
    assert page.title() == HOMEPAGES[language][1]
    assert page.locator("html").get_attribute("lang") == language
    assert page.locator("#selected-studies article").evaluate_all(
        "(items) => items.map(item => item.id)"
    ) == ["project-05", "project-03", "project-06"]
    expected = [f"project-{number:02d}" for number in range(1, 10)]
    assert sorted(page.locator('[id^="project-"]').evaluate_all(
        "(items) => items.map(item => item.id).filter(id => id !== 'project-archive')"
    )) == expected
    assert page.locator("#project-archive .project-row").count() == 6
    assert not page.locator(".verification").evaluate("(details) => details.open")
    page.locator(".verification summary").focus()
    page.keyboard.press("Enter")
    assert page.locator(".evidence-table tbody tr").count() == 9
    assert page.locator(".evidence-table").is_visible()
    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(
            "document.documentElement.scrollWidth <= innerWidth"
        ), f"{language} homepage overflows at {width}px with verification open"
    page.locator(".verification summary").click()

    radios = page.get_by_role("radio")
    assert radios.count() == 5
    assert radios.nth(2).is_checked()
    radios.nth(2).focus()
    page.keyboard.press("ArrowRight")
    assert radios.nth(3).is_checked()
    for ratio, reference in alert_costs().items():
        page.locator(f'input[name="cost-ratio"][value="{ratio}"]').check()
        costs = [reference[rule] for rule in POLICIES]
        assert page.locator(".bar-value").all_text_contents() == [f"{cost:.3f}" for cost in costs]
        reduction = round(100 * (costs[0] - costs[2]) / costs[0])
        assert page.locator("[data-cost-reduction]").inner_text() == f"{reduction}%"
        assert page.locator("[data-current-ratio]").inner_text() == f"{ratio}:1"
    radios.nth(2).check()
    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 900})
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=str(OUTPUT / f"{label}-{width}.png"), full_page=True)
        if width in (1280, 375):
            page.screenshot(path=str(OUTPUT / f"{label}-{width}-viewport.png"))


MARKET = ROOT / "projects/03-china-nev-industry-analytics"
CEILING_SCENARIOS = {
    "48": "S-curve, ceiling 48% (profile-set low)",
    "50": "S-curve, ceiling 50%",
    "70": "S-curve, ceiling 70%",
    "81": "S-curve, ceiling 81% (profile-set high)",
    "100": "S-curve, ceiling 100%",
}


def check_market_scenarios(page) -> None:
    """Check the selector, visible table and announcement against the study CSV."""
    with (MARKET / "results/robustness/scenarios_2026_2028.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        by_model = {row["model"]: row for row in csv.DictReader(stream)}
    chooser = page.locator("#scenario-ceiling")
    assert chooser.input_value() == "70"
    for ceiling, model in CEILING_SCENARIOS.items():
        chooser.select_option(ceiling)
        expected = [f"{float(by_model[model][year]):.1f}%" for year in ("2026", "2027", "2028")]
        assert page.locator(".scenario-value").all_text_contents() == expected
        assert page.locator(".scenario-output").inner_text() == expected[-1]
        row = page.locator(f'tr[data-ceiling="{ceiling}"]')
        assert row.locator("td").all_text_contents() == expected
    chooser.select_option("70")
    page.locator(".scenario-table summary").click()
    assert page.locator(".scenario-table table").is_visible()
    for width in VIEWPORTS:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    page.locator(".scenario-table summary").click()


def main() -> None:
    """Check desktop/mobile and offline rendering; save screenshots or raise on failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Optional installed Chromium/Chrome executable")
    parser.add_argument("--local-url", help="Serve the checkout over HTTP when file URLs are unavailable")
    parser.add_argument("--live-url", help="Also verify the deployed homepage and its same-site links")
    args = parser.parse_args()
    local_url = args.local_url.rstrip("/") + "/" if args.local_url else None

    def local_page(path: Path) -> str:
        return urljoin(local_url, path.relative_to(ROOT).as_posix()) if local_url else path.as_uri()

    OUTPUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        blocked: list[str] = []

        def block_network(route):
            if local_url and route.request.url.startswith(local_url):
                route.continue_()
                return
            blocked.append(route.request.url)
            route.abort()

        context.route(re.compile(r"^https?://"), block_network)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(local_page(ROOT / "index.html"))
        check_homepage(page, "en", "homepage-en")
        page.locator('nav a[hreflang="zh-CN"]').click()
        check_homepage(page, "zh-CN", "homepage-zh")
        page.locator('nav a[hreflang="en"]').click()
        assert page.title() == HOMEPAGES["en"][1]
        page.goto(local_page(ROOT / "index.html") + "#project-04")
        expect(page.locator("#project-04")).to_be_in_viewport()
        assert not errors, errors

        no_script = browser.new_context(java_script_enabled=False)
        no_script.route(re.compile(r"^https?://"), block_network)
        static_page = no_script.new_page()
        for filename, _ in HOMEPAGES.values():
            static_page.goto(local_page(ROOT / filename))
            assert static_page.locator("#selected-studies article").count() == 3
            assert static_page.locator("#project-08").is_visible()
            assert static_page.locator(".ratio-controls").is_hidden()
            assert static_page.locator(".bar-value").all_text_contents() == ["0.488", "0.435", "0.363"]
            static_page.locator(".verification summary").click()
            assert static_page.locator(".evidence-table").is_visible()
        static_page.goto(local_page(MARKET / "SCENARIOS.zh-CN.html"))
        assert static_page.locator(".scenario-controls").is_hidden()
        assert static_page.locator(".scenario-output").inner_text() == "65.0%"
        static_page.locator(".scenario-table summary").click()
        assert static_page.locator(".scenario-table tbody tr").count() == 5
        assert static_page.locator(".scenario-table table").is_visible()
        no_script.close()
        print("Bilingual homepages: four widths, cost-ratio controls against the source CSV, keyboard, and no-JS reading passed")
        for filename in ("FIRST_READ.html", "SCENARIOS.zh-CN.html"):
            page.goto(local_page(MARKET / filename) + "#scenarios")
            check_market_scenarios(page)
            page.set_viewport_size({"width": 1280, "height": 900})
            page.locator("#scenarios").screenshot(path=str(OUTPUT / f"scenarios-{filename}.png"))
        print("Market scenarios: both languages, five ceilings and no-JS table passed")

        page.goto(local_page(ROOT / "brief.html"))
        assert page.title() == "Jiayu Yan | One-page Business Analytics Brief"
        assert page.locator(".brief-cases article").count() == 3
        assert page.locator("a[download]").get_attribute("href").endswith("jiayu-yan-portfolio-brief.pdf")
        for width in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
        assert not errors, errors
        for number in range(3, 6):
            folder = next((ROOT / "projects").glob(f"{number:02d}-*"))
            brief = folder / "FIRST_READ.html"
            page.goto(local_page(brief))
            for width in (1280, 375, 320):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                ), f"{brief}: overflow at {width}px"
                for image in page.locator("img").all():
                    image.scroll_into_view_if_needed()
                    page.wait_for_function(
                        "(img) => img.complete && img.naturalWidth > 0",
                        arg=image.element_handle(),
                    )
                page.screenshot(path=str(OUTPUT / f"brief-{number:02d}-{width}.png"), full_page=True)
            assert not errors, errors
        page.goto(local_page(ROOT / "projects/06-nlp-job-postings/report.html"))
        assert page.title() == "Does the Skill Signal Help? | Jiayu Yan"
        assert page.locator("figure img").count() == 3
        page.wait_for_function(
            "() => [...document.querySelectorAll('figure img')].every(img => img.complete && img.naturalWidth > 0)"
        )
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            ), f"NLP report overflows at {width}px"
            page.screenshot(path=str(OUTPUT / f"nlp-report-{width}.png"), full_page=True)
        assert not errors, errors
        for button in page.locator(".sim-btn").all():
            button.click()
            assert button.get_attribute("aria-pressed") == "true"
            assert page.locator('.sim-btn[aria-pressed="true"]').count() == 1
            assert page.locator("#case-body").inner_text()
        page.goto(local_page(ROOT / "projects/07-market-direction/report.html"))
        assert page.title() == "When the baseline wins | Jiayu Yan"
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for image in page.locator("img").all():
                assert image.evaluate("(img) => img.complete && img.naturalWidth > 0")
        assert not errors, errors
        coach = ROOT / "projects/09-english-speaking-coach"
        page.goto(local_page(coach / "PROJECT.html"))
        assert page.title() == "09 · English Speaking Coach — Jiayu Yan"
        assert page.locator("figure img").count() == 4
        page.wait_for_function(
            "() => [...document.querySelectorAll('figure img')].every(img => img.complete && img.naturalWidth > 0)"
        )
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Coach brief overflows at {width}px"
            page.screenshot(path=str(OUTPUT / f"coach-brief-{width}.png"), full_page=True)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(local_page(coach / "app/english-coach.html"))
        page.on("dialog", lambda dialog: dialog.accept())
        assert page.title() == "英语口语小助手 · 离线演示"
        assert page.locator("#storage-note").is_hidden()
        page.click("[data-tour=setup]")
        page.click("#start-setting")
        page.locator(".choice-group button", has_text="不确定").click()
        for answer in ("She goes to school every day.", "would like", "will stay"):
            page.locator(".choice-group button", has_text=answer).first.click()
        page.locator(".choice-group button", has_text="cafe").click()
        page.locator(".sim-row button").first.click()
        page.wait_for_selector(".word-card .word-progress")
        assert page.locator("#train-title").inner_text() == "学新词"
        for index in range(5):
            page.locator(".sim-row button").nth(1 if index == 1 else 0).click()
            page.wait_for_timeout(250)
        assert page.locator("#train-title").inner_text() == "对话练习"
        for _ in range(3):
            page.locator(".chips button").first.click()
            page.click("#send")
            page.wait_for_timeout(250)
        assert page.locator("#train-title").inner_text() == "今日总结"
        assert "对话评分" in page.locator(".summary-card").inner_text()
        page.click("[data-tour=resume]")
        page.click("#resume-training")
        page.wait_for_selector(".word-card .word-progress")
        assert page.locator(".word-progress").inner_text().startswith("第 3 /")
        page.click("[data-tour=free]")
        page.wait_for_selector(".msg.assistant")
        page.wait_for_function("() => !busy")
        page.fill("#input", "咖啡店点单怎么说")
        page.click("#send")
        page.wait_for_selector(".retrieval-card .rv-hit")
        head = page.locator(".tool-card .tool-head").first
        assert head.get_attribute("aria-expanded") == "false"
        head.click()
        assert head.get_attribute("aria-expanded") == "true"
        assert "ms" in page.locator(".tool-card .tool-ms").first.inner_text()
        page.wait_for_selector(".trace-panel")
        with page.expect_download() as download:
            page.click("#export-trace")
        assert download.value.suggested_filename.startswith("english-coach-trace-")
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 800})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Coach demo overflows at {width}px"
            page.screenshot(path=str(OUTPUT / f"coach-demo-{width}.png"))
        assert not errors, errors
        print("Project 09: brief figures and the offline demo route, resume, tools and trace export passed")
        page.set_viewport_size({"width": 1280, "height": 900})
        assert not blocked, f"Research brief requested the network: {blocked}"
        page.set_viewport_size({"width": 1280, "height": 900})
        paths = sorted(CHARTS.glob("*.html"))
        assert len(paths) == 4, f"Expected four charts, found {len(paths)}"
        for path in paths:
            errors.clear()
            page.goto(local_page(path), wait_until="load")
            page.wait_for_function("""() => {
                const plot = document.querySelector('.js-plotly-plot');
                if (plot && plot._fullLayout && plot.data && plot.data.length) {
                    return !!plot.querySelector('svg.main-svg');
                }
                return [...document.querySelectorAll('canvas')].some(
                    canvas => canvas.width > 0 && canvas.height > 0
                );
            }""", timeout=20000)
            assert not errors, f"{path.name}: {errors}"
            if path.name == "03_calendar_heatmap.html":
                page.wait_for_selector(".heatmaplayer image")
                assert page.evaluate(
                    "document.querySelector('.js-plotly-plot')._fullData[0].z.length"
                ) == 7
                page.get_by_text("2012", exact=True).click()
                page.wait_for_function(
                    "document.querySelector('.js-plotly-plot').data[1].visible === true"
                )
            assert not blocked, f"Offline page requested the network: {blocked}"
            page.screenshot(path=str(OUTPUT / f"{path.stem}.png"), full_page=True)
            print(f"{path.name}: rendered with HTTP(S) blocked")
        context.close()
        if args.live_url:
            live = browser.new_context()
            page = live.new_page()
            live_errors: list[str] = []
            page.on("pageerror", lambda error: live_errors.append(str(error)))
            response = page.goto(args.live_url, wait_until="load")
            assert response and response.status == 200
            check_homepage(page, "en", "live-homepage-en")
            links = set()
            for language in HOMEPAGES:
                if language == "zh-CN":
                    page.locator('nav a[hreflang="zh-CN"]').click()
                    check_homepage(page, "zh-CN", "live-homepage-zh")
                links.update(page.locator("a").evaluate_all(
                    "(links) => links.map(a => a.href).filter("
                    "url => new URL(url).origin === location.origin).map(url => url.split('#')[0])"
                ))
            for url in sorted(links):
                result = live.request.get(url)
                assert result.status == 200, f"{url}: HTTP {result.status}"
            site_url = response.url
            for filename in ("FIRST_READ.html", "SCENARIOS.zh-CN.html"):
                scenario_url = urljoin(site_url, (MARKET / filename).relative_to(ROOT).as_posix())
                result = page.goto(scenario_url)
                assert result and result.status == 200
                check_market_scenarios(page)
            pdf = live.request.get(urljoin(site_url, "assets/portfolio/jiayu-yan-portfolio-brief.pdf"))
            assert pdf.status == 200 and pdf.body().startswith(b"%PDF")
            assert not live_errors, live_errors
            print(f"Live homepages: both languages, four widths, cost comparisons and {len(links)} same-site links passed.")
            live.close()
        browser.close()
    print("Homepage, briefs 03–05, NLP, market and coach reports, the coach demo, cost controls and four offline charts passed.")


if __name__ == "__main__":
    main()

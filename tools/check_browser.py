"""Render the homepage and standalone charts with all HTTP(S) requests blocked."""
from __future__ import annotations

from pathlib import Path
import argparse
import re

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / ".runtime" / "browser-checks"
CHARTS = ROOT / "projects" / "04-bike-sharing-interactive-visualization" / "charts"


def main() -> None:
    """Check desktop/mobile and offline rendering; save screenshots or raise on failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", help="Optional installed Chromium/Chrome executable")
    parser.add_argument("--live-url", help="Also verify the deployed homepage and its same-site links")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        blocked: list[str] = []

        def block_network(route):
            blocked.append(route.request.url)
            route.abort()

        context.route(re.compile(r"^https?://"), block_network)
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((ROOT / "index.html").as_uri())
        assert page.locator("#selected-studies article").count() == 4
        assert not page.locator("#project-archive").evaluate("(el) => el.open")
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(OUTPUT / f"selected-{width}.png"), full_page=True)
        page.evaluate("location.hash = 'project-06'")
        page.wait_for_function("document.getElementById('project-archive').open")
        assert page.locator("#project-06").is_visible()
        page.locator("#project-archive").evaluate("(el) => el.open = false")
        page.locator("#project-archive > summary").click()
        expected = [f"{number:02d}" for number in range(1, 10)]
        assert page.locator("section.card").count() == len(expected)
        assert page.locator("section.card h3 .num").all_text_contents() == expected
        assert page.locator(".project-index a").evaluate_all(
            "(links) => links.map(a => a.hash)"
        ) == [f"#project-{number}" for number in expected]
        assert page.title() == "Jiayu Yan — Data Analytics Portfolio"
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            ), f"Homepage overflows at {width}px"
            for image in page.locator(".research-image img").all():
                image.scroll_into_view_if_needed()
                page.wait_for_function(
                    "(img) => img.complete && img.naturalWidth > 0",
                    arg=image.element_handle(),
                )
                assert image.evaluate("(img) => img.complete && img.naturalWidth > 0")
            assert page.locator(".research-image img").count() >= 3
            page.screenshot(path=str(OUTPUT / f"homepage-{width}.png"), full_page=True)
            page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            page.screenshot(path=str(OUTPUT / f"homepage-{width}-viewport.png"))
        assert not errors, errors
        page.locator("#reading-routes > summary").click()
        buttons = page.locator(".route-btn")
        for index, track in enumerate(("all", "ba", "ds", "eng")):
            buttons.nth(index).click()
            assert buttons.nth(index).get_attribute("aria-pressed") == "true"
            assert page.locator('.route-btn[aria-pressed="true"]').count() == 1
            for card in page.locator("section.card").all():
                assert card.evaluate("(el) => getComputedStyle(el).opacity") == "1"
                selected = track != "all" and track in card.get_attribute("data-tracks").split()
                assert ("highlighted" in (card.get_attribute("class") or "")) == selected
        page.goto((ROOT / "index.html").as_uri())
        page.locator('a[hreflang="zh-CN"]').click()
        assert page.title() == "闫佳玉 — 数据分析作品集"
        assert page.locator("html").get_attribute("lang") == "zh-CN"
        assert page.locator("#selected-studies article").count() == 4
        assert not page.locator("#project-archive").evaluate("(el) => el.open")
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(OUTPUT / f"chinese-{width}.png"), full_page=True)
        page.locator('a[href="#project-04"]').click()
        assert page.locator("#project-archive").evaluate("(el) => el.open")
        assert page.locator("#project-04").is_visible()
        page.reload()
        assert page.locator("#project-archive").evaluate("(el) => el.open")
        page.locator("#project-archive > summary").click()
        assert not page.locator("#project-archive").evaluate("(el) => el.open")
        page.locator("#project-archive > summary").focus()
        page.keyboard.press("Enter")
        assert page.locator("#project-archive").evaluate("(el) => el.open")
        page.locator('nav a[hreflang="en"]').click()
        assert page.title() == "Jiayu Yan — Data Analytics Portfolio"
        assert not errors, errors
        # The translated content and directory remain readable without JavaScript.
        no_script = browser.new_context(java_script_enabled=False)
        no_script.route(re.compile(r"^https?://"), block_network)
        static_page = no_script.new_page()
        static_page.goto((ROOT / "index.zh-CN.html").as_uri())
        assert static_page.locator("#selected-studies article").count() == 4
        static_page.locator("#project-archive > summary").click()
        assert static_page.locator("#project-08").is_visible()
        no_script.close()
        print("Chinese homepage: three widths, language switches, deep link, keyboard and no-JS reading passed")
        for number in range(3, 6):
            folder = next((ROOT / "projects").glob(f"{number:02d}-*"))
            brief = folder / "FIRST_READ.html"
            page.goto(brief.as_uri())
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
        page.goto((ROOT / "projects/06-nlp-job-postings/report.html").as_uri())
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
        page.goto((ROOT / "projects/07-market-direction/report.html").as_uri())
        assert page.title() == "When the baseline wins | Jiayu Yan"
        for width in (1280, 375, 320):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            for image in page.locator("img").all():
                assert image.evaluate("(img) => img.complete && img.naturalWidth > 0")
        assert not errors, errors
        coach = ROOT / "projects/09-english-speaking-coach"
        page.goto((coach / "PROJECT.html").as_uri())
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
        page.goto((coach / "app/english-coach.html").as_uri())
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
            page.goto(path.as_uri(), wait_until="load")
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
            response = page.goto(args.live_url, wait_until="networkidle")
            assert response and response.status == 200
            assert page.locator("h1").inner_text() == "Data analytics.\nEvidence for decisions."
            assert page.locator("section.card h3 .num").all_text_contents() == expected
            page.locator("#project-archive").evaluate("(el) => el.open = true")
            for width in (1280, 375, 320):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                for image in page.locator(".research-image img").all():
                    image.scroll_into_view_if_needed()
                    page.wait_for_function(
                        "(img) => img.complete && img.naturalWidth > 0",
                        arg=image.element_handle(),
                    )
                    assert image.evaluate("(img) => img.complete && img.naturalWidth > 0")
                page.screenshot(path=str(OUTPUT / f"live-homepage-{width}.png"), full_page=True)
            links = page.locator("a").evaluate_all(
                "(links) => [...new Set(links.map(a => a.href).filter("
                "url => url.startsWith(location.origin) && !url.includes('#')))]"
            )
            for url in links:
                result = live.request.get(url)
                assert result.status == 200, f"{url}: HTTP {result.status}"
            print(f"Live homepage: three viewport widths, images, order and {len(links)} same-site links passed.")
            live.close()
        browser.close()
    print("Homepage, briefs 03–05, NLP, market and coach reports, the coach demo, route controls and four offline charts passed.")


if __name__ == "__main__":
    main()

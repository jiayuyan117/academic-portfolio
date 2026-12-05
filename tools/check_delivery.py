"""Check committed delivery artifacts, homepage links and offline chart resources."""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
import hashlib
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from rebuild import PROJECTS, ROOT


class Page(HTMLParser):
    """Collect page IDs, links and resources, rejecting duplicate IDs."""
    def __init__(self, path: Path):
        super().__init__(convert_charrefs=True)
        self.path = path
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.resources: list[str] = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        """Record identifiers and resource URLs from an HTML opening tag."""
        attr = dict(attrs)
        if attr.get("id"):
            if attr["id"] in self.ids:
                raise AssertionError(f"{self.path}: duplicate id {attr['id']}")
            self.ids.add(attr["id"])
        if tag == "a" and attr.get("href"):
            self.links.append(attr["href"])
        if tag in {"script", "img", "iframe", "source"} and attr.get("src"):
            self.resources.append(attr["src"])
        if tag == "link" and attr.get("href"):
            self.resources.append(attr["href"])


def check_local_link(page: Page, value: str) -> None:
    """Raise AssertionError if a relative URL is missing or leaves the repository."""
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return
    target = (page.path.parent / unquote(parts.path)).resolve() if parts.path else page.path
    if not target.is_relative_to(ROOT):
        raise AssertionError(f"{page.path}: link leaves repository: {value}")
    if not target.exists():
        raise AssertionError(f"{page.path}: missing link target: {value}")
    if parts.fragment and target.suffix == ".html":
        destination = page if target == page.path else Page(target)
        if unquote(parts.fragment) not in destination.ids:
            raise AssertionError(f"{page.path}: missing fragment: {value}")


def count_files(folder: Path, pattern: str, expected: int) -> None:
    """Require an exact count of nonempty artifacts matching the supplied pattern."""
    files = list(folder.glob(pattern))
    if len(files) != expected or any(p.stat().st_size == 0 for p in files):
        raise AssertionError(f"{folder}: expected {expected} nonempty {pattern}, got {len(files)}")


def findings(folder: Path) -> dict:
    """Load generated findings; propagate missing-file and invalid-JSON errors."""
    return json.loads((folder / "outputs/findings.json").read_text(encoding="utf-8"))


def check_project(number: str) -> None:
    """Check artifacts and recorded invariants for a selected Python project."""
    if number == "09":
        folder = ROOT / "projects/09-english-speaking-coach"
        manifest = json.loads((folder / "results/manifest.json").read_text(encoding="utf-8"))
        for group, base in (("inputs", folder), ("results", folder / "results")):
            for name, expected in manifest[group].items():
                target = (base / name).resolve()
                if not target.is_relative_to(folder.resolve()):
                    raise AssertionError("Coach manifest escapes project")
                if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                    raise AssertionError(f"Coach artifact mismatch: {group}/{name}")
        produced = {p.name for p in (folder / "results").iterdir()} - {"manifest.json"}
        assert produced == set(manifest["results"]), produced ^ set(manifest["results"])
        count_files(folder / "results", "*.svg", 4)
        summary = json.loads((folder / "results/retrieval_summary.json").read_text(encoding="utf-8"))
        assert summary["counts"]["all"] == 50 and summary["app_threshold"]["threshold"] == 0.3, summary
        schedule = json.loads((folder / "results/schedule_findings.json").read_text(encoding="utf-8"))
        assert schedule["status"].startswith("simulation under an assumed"), schedule["status"]
        for name in ("PROJECT.html", "app/english-coach.html"):
            page = Page(folder / name)
            for link in page.links + page.resources:
                check_local_link(page, link)
        demo = Page(folder / "app/english-coach.html")
        external = [r for r in demo.resources if urlsplit(r).scheme or r.startswith("//")]
        assert not external, f"Offline demo loads network resources: {external}"
        print("Project 09: result manifest, input hashes, brief links and offline demo passed")
        return
    if number == "07":
        folder = ROOT / "projects/07-market-direction"
        count_files(folder / "results", "*.csv", 6)
        count_files(folder / "results", "*.png", 2)
        report = Page(folder / "report.html")
        for link in report.links + report.resources:
            check_local_link(report, link)
        manifest = json.loads((folder / "results/manifest.json").read_text(encoding="utf-8"))
        assert manifest["test_rows"] == 216 and manifest["source_rows"] == 536
        assert manifest["license"] == "CC BY 4.0"
        print("Project 07: artifacts, provenance and report links passed")
        return
    if number == "06":
        folder = ROOT / "projects/06-nlp-job-postings"
        manifest = json.loads((folder / "results/manifest.json").read_text(encoding="utf-8"))
        for name, expected in manifest["sha256"].items():
            target = (folder / name).resolve()
            if not target.is_relative_to(folder.resolve()):
                raise AssertionError("NLP manifest escapes project")
            if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
                raise AssertionError(f"NLP artifact mismatch: {name}")
        report = Page(folder / "report.html")
        for link in report.links + report.resources:
            check_local_link(report, link)
        source = json.loads((folder / "results/source_audit.json").read_text(encoding="utf-8"))
        assert source["jobs"] == 21663 and source["verified_source_references"] == 22213
        assert source["status"] == "passed" and not any(source["employer_overlap"].values())
        print("Project 06: evidence manifest and report links passed")
        return
    folder = ROOT / "projects" / PROJECTS[number][0]
    if number in {"03", "04", "05"}:
        names = ("FIRST_READ.html", "SCENARIOS.zh-CN.html") if number == "03" else ("FIRST_READ.html",)
        for name in names:
            brief = Page(folder / name)
            for link in brief.links + brief.resources:
                check_local_link(brief, link)
    if number in {"01", "02"}:
        result = json.loads((folder / "results/verification.json").read_text(encoding="utf-8"))
        tables, values = {"01": (11, 252), "02": (8, 334)}[number]
        expected = {
            "status": "passed",
            "error_outputs": 0,
            "environment_verified": True,
            "analysis_source_synchronized": True,
            "source_hashes_verified": True,
            "primary_content_english": True,
            "reference_tables_verified": tables,
            "numeric_values_compared": values,
            "comparison_rtol": 1e-6,
            "comparison_atol": 1e-8,
        }
        for key, value in expected.items():
            if result.get(key) != value:
                raise AssertionError(f"{folder}: verification {key} != {value!r}: {result}")
        for name in ("FIRST_READ.html", "Research_Analysis.html"):
            if not (folder / name).is_file():
                raise AssertionError(f"{folder}: missing {name}")
        if number == "02":
            robust = json.loads((folder / "results/robustness_summary.json").read_text(encoding="utf-8"))
            assert robust["evaluation"]["days"] == 500, robust
            fevd = robust["fevd_xgh_from_szh_h10_pct"]
            assert fevd["Cholesky [XGH, SZH]"] < fevd["Generalized (order-free)"] < fevd["Cholesky [SZH, XGH]"], fevd
    elif number == "03":
        count_files(folder / "data", "*.csv", 7)
        count_files(folder / "charts", "*.png", 8)
        count_files(folder / "charts_en", "*.png", 8)
        count_files(folder / "results", "*.csv", 4)
        backtest = json.loads((folder / "results/backtest_findings.json").read_text(encoding="utf-8"))
        assert backtest["origins"] == [2020, 2021, 2022, 2023, 2024], backtest
        assert backtest["actual_2025"] == 47.9, backtest
    elif number == "04":
        count_files(folder / "charts", "*.html", 4)
        data = findings(folder)
        assert data["hourly_rows"] == 17379, data
        assert data["hourly_vs_daily_abs_diff"] == 0, data
        for path in (folder / "charts").glob("*.html"):
            page = Page(path)
            for resource in page.resources:
                if resource.startswith("data:"):
                    continue
                if urlsplit(resource).scheme or resource.startswith("//"):
                    raise AssertionError(f"{path}: network resource {resource}")
                check_local_link(page, resource)
    elif number == "05":
        count_files(folder / "figures", "*.png", 8)
        data = findings(folder)
        assert data["hourly_rows"] == 43824, data
        assert data["longest_gap_hours"] == 155, data
        assert data["hours_left_missing"] == 1891, data
        assert data["observed_pm25_hours"] == 41757, data
        assert data["analysis_excluded_missing_hours"] == 2067, data
        alert = json.loads((folder / "outputs/alert_findings.json").read_text(encoding="utf-8"))
        assert alert["split"] == "fit 2010-2012, threshold 2013, test 2014", alert
        assert set(alert["rules"]) == {"Persistence (baseline)", "Logistic, today's data",
                                       "Logistic + perfect weather forecast"}, alert
    print(f"Project {number}: delivery checks passed")


def main() -> None:
    """Check dependency encoding, selected artifacts, and homepage local links."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", choices=[*PROJECTS, "06", "07", "09"])
    args = parser.parse_args()
    for path in [ROOT / "requirements.txt", *sorted((ROOT / "projects").glob("*/requirements.txt"))]:
        data = path.read_bytes()
        if data.startswith(b"\xef\xbb\xbf"):
            raise AssertionError(f"{path}: UTF-8 BOM is not permitted")
        data.decode("utf-8")
    for number in [args.project] if args.project else [*PROJECTS, "06", "07", "09"]:
        check_project(number)
    if not args.project:
        page = Page(ROOT / "index.html")
        expected = {f"project-{n:02}" for n in range(1, 10)}
        actual = {value for value in page.ids if re.fullmatch(r"project-\d+", value)}
        assert actual == expected, (actual, expected)
        for link in page.links + page.resources:
            check_local_link(page, link)
        print("Homepage: nine project anchors and all local links checked")
        chinese = Page(ROOT / "index.zh-CN.html")
        actual = {value for value in chinese.ids if re.fullmatch(r"project-\d+", value)}
        assert actual == expected, (actual, expected)
        assert "index.zh-CN.html" in page.links and "index.html" in chinese.links
        for link in chinese.links + chinese.resources:
            check_local_link(chinese, link)
        print("Chinese homepage: nine anchors, language switch and all local links checked")
        brief = Page(ROOT / "brief.html")
        for link in brief.links + brief.resources:
            check_local_link(brief, link)
        pdf = ROOT / "assets/portfolio/jiayu-yan-portfolio-brief.pdf"
        assert pdf.read_bytes().startswith(b"%PDF"), pdf
        for name in ("README.md", "README.zh-CN.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for value in re.findall(r"\[[^\]]+\]\(([^)\s]+)\)", text):
                check_local_link(page, value)
        print("Bilingual README: relative link targets checked (Markdown anchors excluded)")


if __name__ == "__main__":
    main()

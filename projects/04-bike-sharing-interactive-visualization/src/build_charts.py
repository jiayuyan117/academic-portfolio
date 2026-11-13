"""Build the interactive bike-sharing visualisations, statistical layer and reports.

Input  : data/hour.csv, data/day.csv  (UCI Bike Sharing Dataset, 2011-2012)
Output : charts/*.html   four self-contained, offline Plotly pages
         outputs/*.csv   the aggregates and model tables behind each figure
         figures/model_*.png, figures/forecast_*.png  statistical figures
         outputs/findings.json, outputs/model_findings.json, outputs/manifest.json
         README.md, FIRST_READ.html  generated from the computed findings

Design notes
------------
* Every figure states what each visual channel encodes, because the common
  failure mode in these charts is a legend that silently mixes "number of
  observations" with "number of rides".
* The density contour is a *sample-count* density. Ride volume is encoded by
  marker size on a separate scatter layer, never by the contour fill.
* The calendar heatmap uses real calendar dates and the daily totals from
  day.csv, and the hourly table is independently re-aggregated to cross-check
  them. The cross-check difference is reported rather than assumed to be zero.
* Season names follow the dates, not the UCI readme: code 1 covers
  21 Dec - 20 Mar, so it is labelled Winter (the readme says "springer").
* ``demand_model.run()`` adds the audit, effect estimates and backtest.
"""

from __future__ import annotations

import html as html_lib
import json
from html.parser import HTMLParser
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import plotly.graph_objects as go


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CHARTS = ROOT / "charts"
OUTPUTS = ROOT / "outputs"

SEASONS = {1: "Winter", 2: "Spring", 3: "Summer", 4: "Fall"}
WEATHER = {1: "Clear", 2: "Mist/cloudy", 3: "Light rain/snow", 4: "Severe weather"}
SEASON_ORDER = ["Winter", "Spring", "Summer", "Fall"]
# Okabe-Ito colours, shared with the static model figures.
SEASON_COLOURS = {"Winter": "#0072B2", "Spring": "#009E73", "Summer": "#E69F00",
                  "Fall": "#D55E00"}
INK, ACCENT = "#243c45", "#146964"

# Each delivered HTML carries its own runtime and data, including the animation.
PLOTLY_JS = True

RANDOM_STATE = 42

CHART_PAGES = {
    "01_sunburst.html": (
        "Ride composition: season, weather, time of day",
        "Rings from the centre: season, then weather, then time-of-day period. Segment "
        "area is the total number of rides. Hover for the share of the parent ring; click "
        "a segment to zoom in and click the centre to zoom out. Seasons are date-based "
        "(Winter = 21 Dec to 20 Mar).",
        "../outputs/03_sunburst_aggregation.csv"),
    "02_density_contour.html": (
        "Demand in temperature-humidity space",
        "Blue contours count how many observed hours fall in each temperature-humidity "
        "cell; they do not measure demand. Dots are 1,200 hours sampled with seed 42: dot "
        "size and colour show rides in that hour.",
        "../data/hour.csv"),
    "03_calendar_heatmap.html": (
        "Daily ride volume on the real calendar",
        "Rows are weekdays and columns are weeks starting Monday. Colour is rides per "
        "day on one scale for both years; use the year buttons above the chart to switch. "
        "Blank cells are calendar padding, not zero-ride days.",
        "../outputs/04_daily_calendar_crosscheck.csv"),
    "04_season_timeline.html": (
        "Seasonal temperature against wind speed",
        "Each dot is one hour: x is normalised temperature, y is normalised wind speed, "
        "size is rides per hour and opacity is humidity. Use Play or the season slider. "
        "The quietest decile is excluded and at most 1,000 hours per season are sampled "
        "with seed 42, so this is not the full distribution.",
        "../data/hour.csv"),
}

PAGE_STYLE = (
    "*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}"
    "body{margin:0;background:#f6f5f0;color:#243c45;font:16px/1.6 system-ui,sans-serif}"
    "header,main,footer{max-width:1100px;margin:auto;padding:0 16px}"
    "header{padding-top:18px}h1{font:700 clamp(22px,4vw,32px)/1.2 Georgia,serif;color:#14252c;"
    "margin:.4em 0}nav{font-size:14px}a{color:#146964}a:focus-visible{outline:3px solid #146964;"
    "outline-offset:3px}p{max-width:75ch;overflow-wrap:anywhere}"
    "figure{margin:12px 0;background:#fff;border:1px solid #d2ddd9;border-radius:10px;padding:6px}"
    ".chart{width:100%;height:clamp(440px,74vh,700px)}.chart.tall{height:clamp(560px,88vh,780px)}"
    "figcaption{font-size:14px;padding:6px 8px}footer{font-size:13px;color:#536471;padding-bottom:24px}"
)


class _ResourceParser(HTMLParser):
    """Inspect tags without mistaking URLs inside Plotly.js for asset loads."""

    def __init__(self):
        super().__init__()
        self.external_resources = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "iframe", "img", "source"} and attrs.get("src"):
            self.external_resources.append(attrs["src"])
        if tag == "link" and attrs.get("href"):
            self.external_resources.append(attrs["href"])


def validate_offline_html(html: str) -> None:
    parser = _ResourceParser()
    parser.feed(html)
    if parser.external_resources:
        raise ValueError(f"HTML requires external assets: {parser.external_resources}")
    if "plotly.js v" not in html.lower() or "Plotly.newPlot" not in html:
        raise ValueError("Missing inline Plotly runtime or chart")


def chart_page(fragment: str, filename: str) -> str:
    """Wrap a Plotly fragment in an accessible, responsive standalone page."""
    title, guide, data_link = CHART_PAGES.get(
        filename, (filename, "Interactive Plotly chart.", "../outputs/findings.json"))
    esc = html_lib.escape
    tall = " tall" if filename == "04_season_timeline.html" else ""
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)} | 04 Bike sharing | Jiayu Yan</title>"
        f"<style>{PAGE_STYLE}</style></head><body>\n"
        '<header><nav aria-label="Project navigation"><a href="../FIRST_READ.html">Research brief</a>'
        ' &middot; <a href="../README.md">Methods and findings</a>'
        f' &middot; <a href="{esc(data_link)}">Data behind this chart</a></nav>\n'
        f"<h1>{esc(title)}</h1><p id=\"chart-guide\">{esc(guide)}</p></header>\n"
        f'<main><figure aria-describedby="chart-guide"><div class="chart{tall}">{fragment}</div>'
        "<figcaption>Source: UCI Bike Sharing Dataset (Capital Bikeshare, Washington D.C., "
        "2011-2012). Keyboard and screen-reader users can use the linked table, which "
        "holds the same values.</figcaption></figure></main>\n"
        "<footer><p>Offline supported: this chart includes everything needed to view it "
        "(Plotly.js and data are embedded; no network requests).</p></footer>\n"
        "</body></html>\n")


def write_offline_html(figure: go.Figure, filename: str) -> None:
    """One export path for every chart; no CDN or MathJax download."""
    figure.update_layout(
        font=dict(family="system-ui, -apple-system, Segoe UI, sans-serif", color=INK),
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff", autosize=True, height=None)
    if not figure.layout.sliders:
        figure.update_layout(margin_b=60)
    fragment = figure.to_html(
        include_plotlyjs=PLOTLY_JS, include_mathjax=False, full_html=False,
        div_id="chart-" + Path(filename).stem.replace("_", "-"),
        default_width="100%", default_height="100%",
        auto_play=False, config={"responsive": True, "displaylogo": False})
    html = chart_page(fragment, filename)
    validate_offline_html(html)
    (CHARTS / filename).write_text(html, encoding="utf-8")

def time_period(hour: int) -> str:
    """Bucket an hour-of-day into the five commuting periods used throughout."""
    if hour <= 5:
        return "Night/early"
    if hour <= 9:
        return "Morning peak"
    if hour <= 16:
        return "Day off-peak"
    if hour <= 20:
        return "Evening peak"
    return "Night"


def parse_dates(series: pd.Series) -> pd.Series:
    """Parse the ``dteday`` column of either input file.

    The two shipped files do not agree on a date format: ``hour.csv`` stores
    ``2011/1/1`` while ``day.csv`` stores ``2011-01-01``. Joining them on the
    raw string therefore matches nothing, which silently voids any
    hourly-vs-daily reconciliation. Both are normalised to datetimes here and
    the join below uses that normalised key.
    """
    return pd.to_datetime(series, format="mixed").dt.normalize()


def load_hourly() -> pd.DataFrame:

    df = pd.read_csv(DATA / "hour.csv")
    df["date"] = parse_dates(df["dteday"])
    df["timestamp"] = df["date"] + pd.to_timedelta(df["hr"], unit="h")

    df["season_label"] = df["season"].map(SEASONS)
    df["weather_label"] = df["weathersit"].map(WEATHER)
    df["time_period"] = df["hr"].map(time_period)
    non_zero = df["cnt"].replace(0, np.nan)
    df["share_registered"] = df["registered"] / non_zero
    df["share_casual"] = df["casual"] / non_zero
    return df


def user_type_share(df: pd.DataFrame) -> pd.DataFrame:
    """Casual vs registered split of total rides."""
    table = pd.DataFrame({
        "user_type": ["Casual", "Registered"],
        "rides": [int(df["casual"].sum()), int(df["registered"].sum())],
    })
    table["share"] = table["rides"] / table["rides"].sum()
    return table


def registered_share(users: pd.DataFrame) -> float:
    """Select by user type, independently of row order or integer labels."""
    indexed = users.set_index("user_type")
    if not indexed.index.is_unique:
        raise ValueError("User types must be unique")
    return float(indexed.loc["Registered", "share"])


def sunburst_table(df: pd.DataFrame) -> pd.DataFrame:
    """Rides aggregated over season -> weather -> time period."""
    table = df.groupby(["season_label", "weather_label", "time_period"], as_index=False).agg(
        rides=("cnt", "sum"), records=("cnt", "size"))
    parent_total = table.groupby(["season_label", "weather_label"])["rides"].transform("sum")
    table["share_of_parent"] = table["rides"] / parent_total
    return table


def _rgba(hex_colour: str, alpha: float) -> str:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{alpha})"


def build_sunburst(table: pd.DataFrame) -> None:
    """Three-level composition of ride volume, with explicit parent shares."""
    labels, parents, values = ["All"], [""], [int(table["rides"].sum())]
    colours = ["#ffffff"]
    seasons = [s for s in SEASON_ORDER if s in set(table["season_label"])]
    for season in seasons:
        by_season = table[table["season_label"] == season]
        base = SEASON_COLOURS.get(season, ACCENT)
        labels.append(season)
        parents.append("All")
        values.append(int(by_season["rides"].sum()))
        colours.append(_rgba(base, 0.95))
        for weather, by_weather in by_season.groupby("weather_label"):
            node = f"{season} | {weather}"
            labels.append(node)
            parents.append(season)
            values.append(int(by_weather["rides"].sum()))
            colours.append(_rgba(base, 0.65))
            for row in by_weather.itertuples():
                labels.append(f"{node} | {row.time_period}")
                parents.append(node)
                values.append(int(row.rides))
                colours.append(_rgba(base, 0.38))

    figure = go.Figure(go.Sunburst(
        labels=labels, parents=parents, values=values, branchvalues="total",
        marker=dict(colors=colours, line=dict(color="#ffffff", width=1)),
        hovertemplate=("<b>%{label}</b><br>Rides: %{value:,}"
                       "<br>Share of parent: %{percentParent:.1%}<extra></extra>")))
    figure.update_layout(
        title="Ride composition: season &#8594; weather &#8594; time of day",
        margin=dict(t=60, l=10, r=10, b=10))
    write_offline_html(figure, "01_sunburst.html")


def build_density_contour(df: pd.DataFrame) -> None:
    """Where in temperature-humidity space the observations live, and how busy they are.

    The filled contours are a density of *observations*. Ride volume appears
    only as marker size and colour on the sampled scatter layer, so the two
    quantities can never be read off the same channel.
    """
    sample = df.sample(min(1200, len(df)), random_state=RANDOM_STATE)
    figure = go.Figure()
    figure.add_trace(go.Histogram2dContour(
        x=df["temp"], y=df["hum"], colorscale="Blues", contours_coloring="fill",
        nbinsx=35, nbinsy=35, name="Observation density", showscale=False,
        hovertemplate="hours in cell: %{z}<extra>Observation density</extra>"))
    figure.add_trace(go.Scatter(
        x=sample["temp"], y=sample["hum"], mode="markers",
        customdata=sample[["cnt", "season_label", "weather_label", "time_period"]],
        marker=dict(size=np.clip(np.sqrt(sample["cnt"]), 3, 28), color=sample["cnt"],
                    colorscale="Viridis", showscale=True,
                    colorbar=dict(title="Rides/hour", thickness=12),
                    line=dict(width=0.5, color="rgba(255,255,255,0.6)")),
        hovertemplate=("temp=%{x:.2f} &nbsp; hum=%{y:.2f}"
                       "<br>rides/hour=%{customdata[0]}"
                       "<br>%{customdata[1]} &middot; %{customdata[2]}"
                       " &middot; %{customdata[3]}<extra></extra>"),
        name="Sampled hours"))
    figure.update_layout(
        title="Demand in temperature-humidity space",
        xaxis_title="Normalised temperature", yaxis_title="Normalised humidity",
        legend=dict(orientation="h", y=-0.18), margin=dict(t=60, l=60, r=20))
    write_offline_html(figure, "02_density_contour.html")


def daily_crosscheck(df: pd.DataFrame) -> pd.DataFrame:
    """Re-aggregate the hourly table to daily totals and compare with day.csv."""
    hourly = df.groupby("date", as_index=False).agg(
        hourly_cnt=("cnt", "sum"), hourly_records=("cnt", "size"))
    day = pd.read_csv(DATA / "day.csv")[
        ["dteday", "cnt", "season", "yr", "mnth", "workingday", "holiday"]
    ].rename(columns={"cnt": "day_csv_cnt"})
    day["date"] = parse_dates(day["dteday"])
    if hourly["date"].isna().any() or day["date"].isna().any():
        raise ValueError("Hourly/daily reconciliation has missing date keys")
    daily = hourly.merge(day.drop(columns="dteday"), on="date", how="outer",
                         validate="one_to_one")
    if daily[["hourly_cnt", "day_csv_cnt"]].isna().any().any():
        raise ValueError("Hourly/daily reconciliation has unmatched calendar dates")
    expected = pd.date_range("2011-01-01", "2012-12-31", freq="D")
    if not pd.DatetimeIndex(daily["date"].sort_values()).equals(expected):
        raise ValueError("Hourly/daily reconciliation requires all 731 calendar dates")
    daily["year"] = daily["date"].dt.year
    daily["weekday"] = daily["date"].dt.day_name()
    daily["crosscheck_diff"] = daily["hourly_cnt"] - daily["day_csv_cnt"]
    if not daily["crosscheck_diff"].eq(0).all():
        raise ValueError("Hourly/daily reconciliation has inconsistent ride totals")
    return daily.sort_values("date").reset_index(drop=True)

def build_calendar_heatmap(daily: pd.DataFrame) -> None:
    """Calendar view on real dates, one selectable layer per year."""
    years = sorted(int(y) for y in daily["year"].dropna().unique())
    figure = go.Figure()
    for year in years:
        block = daily[daily["year"] == year]
        # Heatmap z is a matrix: weekday rows and Monday-based week columns.
        # Padding is blank, not a fabricated zero-demand observation.
        monday = block["date"].min() - pd.Timedelta(days=block["date"].min().dayofweek)
        week = ((block["date"] - monday).dt.days // 7).to_numpy()
        weekdays = block["date"].dt.dayofweek.to_numpy()
        weeks = pd.date_range(monday, periods=int(week.max()) + 1, freq="7D")
        values = np.full((7, len(weeks)), np.nan)
        hover = np.full((7, len(weeks), 4), "", dtype=object)
        values[weekdays, week] = block["day_csv_cnt"].to_numpy()
        hover[weekdays, week] = np.column_stack([
            block["date"].dt.strftime("%Y-%m-%d"),
            block[["day_csv_cnt", "workingday", "holiday"]].astype(str)])
        figure.add_trace(go.Heatmap(
            x=weeks.strftime("%Y-%m-%d"), y=list(range(7)), z=values,
            customdata=hover, hoverongaps=False, xgap=1, ygap=1,
            hovertemplate=("%{customdata[0]}<br>rides=%{customdata[1]}"
                           "<br>workingday=%{customdata[2]}"
                           " &middot; holiday=%{customdata[3]}<extra></extra>"),
            zmin=0, zmax=float(daily["day_csv_cnt"].max()),
            visible=(year == years[0]), colorscale="YlGnBu",
            colorbar=dict(title="Rides/day", thickness=12), name=str(year)))
    figure.update_layout(
        title=f"Daily rides on the calendar - {years[0]}",
        xaxis=dict(type="date", title="Week starting Monday", tickangle=-60, nticks=12),
        yaxis=dict(tickmode="array", tickvals=list(range(7)), autorange="reversed",
                   ticktext=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]),
        margin=dict(t=100, l=50, r=20),
        updatemenus=[dict(
            x=0, y=1.12, xanchor="left", yanchor="bottom", direction="right", type="buttons",
            buttons=[dict(label=str(year), method="update",
                          args=[{"visible": [y == year for y in years]},
                                {"title": f"Daily rides on the calendar - {year}"}])
                     for year in years])])
    write_offline_html(figure, "03_calendar_heatmap.html")


def build_season_timeline(df: pd.DataFrame) -> None:
    """Four weather dimensions in one frame, animated across the seasons.

    x = temperature, y = wind speed, marker size = rides in that hour,
    marker opacity = humidity. Axes are pinned to 0-1 so the frames of the
    animation stay comparable.
    """
    frames = []
    max_rides = float(df["cnt"].max())
    for season in SEASON_ORDER:
        block = df[df["season_label"] == season]
        # Drop the quietest decile so the busy hours are not buried under noise.
        block = block[block["cnt"] >= block["cnt"].quantile(0.10)]
        block = block.sample(min(1000, len(block)), random_state=RANDOM_STATE)
        scatter = go.Scatter(
            x=block["temp"], y=block["windspeed"], mode="markers", name=season,
            marker=dict(
                size=np.clip(4 + 24 * np.sqrt(block["cnt"] / max_rides), 4, 28),
                sizemode="diameter", color=SEASON_COLOURS.get(season, ACCENT),
                opacity=0.25 + 0.65 * block["hum"]),
            customdata=block[["cnt", "hum"]],
            hovertemplate=(
                "temp=%{x:.3f}<br>wind=%{y:.3f}<br>rides/hour=%{customdata[0]}"
                "<br>humidity=%{customdata[1]:.3f}<extra>%{fullData.name}</extra>"))
        frames.append(go.Frame(name=season, data=[scatter], traces=[0]))
    figure = go.Figure(data=frames[0].data, frames=frames)
    animation = dict(frame=dict(duration=1800, redraw=True),
                     transition=dict(duration=0), fromcurrent=True)
    figure.update_layout(
        title="Seasonal temperature vs wind speed",
        margin=dict(t=60, l=60, r=20, b=170),
        xaxis=dict(title="Normalised temperature", range=[0, 1], autorange=False),
        yaxis=dict(title="Normalised wind speed", range=[0, 1], autorange=False),
        sliders=[dict(active=0, y=-0.12, currentvalue=dict(prefix="Season: "), steps=[
            dict(label=season, method="animate",
                 args=[[season], dict(mode="immediate",
                                      frame=dict(duration=0, redraw=True),
                                      transition=dict(duration=0))])
            for season in SEASON_ORDER])],
        updatemenus=[dict(type="buttons", direction="right", x=0, y=-0.34,
                         xanchor="left", yanchor="top", buttons=[
            dict(label="Play", method="animate", args=[None, animation]),
            dict(label="Pause", method="animate",
                 args=[[None], dict(mode="immediate", frame=dict(duration=0),
                                    transition=dict(duration=0))])])])
    write_offline_html(figure, "04_season_timeline.html")
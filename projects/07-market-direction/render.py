"""Generate the English research brief and figures from computed evidence."""
from pathlib import Path
import html
import json
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABELS = {"selected": "Development-selected policy", "prior": "Historical up-rate",
          "half": "Constant 0.5", "local_lr": "Local logistic",
          "return_only": "Return-only logistic", "lagged_global_lr": "Lagged global logistic",
          "pca_lr": "PCA + logistic", "rolling252": "Selected / trailing 252"}
FEATURE_NAMES = {"ret": "return only", "loc": "local", "glb": "local + lagged foreign"}
KINDS = {"tree": "Tree d3", "rf2": "Forest d2", "rf4": "Forest d4", "gbm": "Boosting d2",
         "pca": "PCA(2) + logistic"}
INK, TEAL, GOLD, RED, GREY = "#172d39", "#16736d", "#ae793b", "#a5483f", "#92aaa8"
STYLE = {"font.family": "DejaVu Sans", "font.size": 11, "axes.spines.top": False,
         "axes.spines.right": False, "figure.facecolor": "#faf9f5", "axes.facecolor": "#faf9f5"}


def pretty(name):
    """Readable label for a universe candidate name such as 'lr0.1_glb_w252'."""
    fixed = {"prior": "Historical up-rate (benchmark)", "half": "Constant 0.5",
             "sign_freq": "Up-rate given today's sign"}
    if name in fixed:
        return fixed[name]
    base, feat, *rest = name.split("_")
    kind = KINDS.get(base) or f"Logistic C={base[2:]}"
    return f"{kind} · {FEATURE_NAMES[feat]}" + (" · last 252" if rest else "")


def save(fig, path, dpi=160):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=dpi)
    plt.close(fig)


def primary_figures(out, ci, folds, dev):
    plot = ci[(ci.block == 10) & ~ci.model.isin(["prior", "selected"])].copy()
    fig, ax = plt.subplots(figsize=(10, 4.8))
    for i, row in enumerate(plot.itertuples()):
        ax.plot([row.low, row.high], [i, i], color=TEAL, linewidth=3)
        ax.scatter(row.delta_brier, i, color=INK, s=55, zorder=3)
    ax.set_yticks(range(len(plot)), [LABELS[x] for x in plot.model])
    ax.axvline(0, color=GOLD, linestyle="--")
    ax.set_xlabel("Brier difference versus historical up-rate (negative favours candidate)")
    ax.set_title("Small apparent differences, wide uncertainty", loc="left", pad=18)
    fig.text(.02, .015, "216 out-of-sample days · paired circular block bootstrap · 4,000 draws · block = 10 · pointwise 95% intervals", fontsize=9)
    fig.tight_layout(rect=(0, .05, 1, 1))
    save(fig, out / "uncertainty.png", dpi=180)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    dev.plot.barh(ax=axes[0], color=[TEAL if n == "prior" else GREY for n in dev.index])
    axes[0].set(xlabel="Mean development Brier (lower is better)", ylabel="",
                title="Selection includes the simple benchmark")
    for name in ("prior", "local_lr", "return_only", "lagged_global_lr"):
        g = folds[folds.model == name]
        axes[1].plot(g.fold + 1, g.brier, marker="o", label=LABELS[name])
    axes[1].set(xlabel="Chronological test block", ylabel="Brier score",
                title="Performance varies across time", xticks=range(1, 6))
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    save(fig, out / "selection.png", dpi=180)


def universe_figure(path, tests, summary):
    t = tests.sort_values("delta_brier", ascending=False).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(10, 8.2))
    for i, row in t.iterrows():
        colour = RED if row.block_low > 0 else TEAL
        ax.plot([row.block_low, row.block_high], [i, i], color=colour, linewidth=2.4, alpha=.85)
        ax.scatter(row.delta_brier, i, color=INK, s=28, zorder=3)
    ax.set_yticks(range(len(t)), [pretty(m) for m in t.model], fontsize=9)
    ax.axvline(0, color=GOLD, linestyle="--")
    ax.set_xlabel("Brier difference versus historical up-rate (negative favours candidate)")
    ax.set_title(f"{len(t)} candidates: none clears the benchmark", loc="left", pad=14)
    fig.text(.02, .012, f"Pointwise 95% circular-block intervals (block 10). Red: reliably worse than the benchmark. "
             f"Hansen SPA p = {summary['spa_consistent']:.2f}; White RC p = {summary['reality_check']:.2f}.", fontsize=8.5)
    fig.tight_layout(rect=(0, .03, 1, 1))
    save(fig, path)


def null_figure(path, nulls, summary, perm):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2))
    axes[0].hist(nulls.spa_consistent, bins=40, color=GREY)
    axes[0].axvline(summary["spa_statistic"], color=RED, linewidth=2)
    axes[0].set(title="SPA: best studentised gain vs. its null", xlabel="max(0, max t-statistic) under H0",
                ylabel="Bootstrap draws")
    axes[0].text(.97, .92, f"observed {summary['spa_statistic']:.2f}\np = {summary['spa_consistent']:.2f}",
                 transform=axes[0].transAxes, ha="right", va="top", fontsize=9)
    for colour, row in zip((TEAL, GOLD, INK), perm.itertuples()):
        null = nulls[f"perm_{row.model}"].dropna()
        axes[1].hist(null * 1e3, bins=30, histtype="step", color=colour, linewidth=1.6,
                     label=f"{pretty(row.model)} (p = {row.p_value:.2f})")
        axes[1].axvline(row.observed_delta_brier * 1e3, color=colour, linestyle="--")
    axes[1].set(title="Label-rotation nulls, refitted per fold", xlabel="Brier difference × 1000 (dashed = observed)",
                ylabel="Permutation draws")
    axes[1].legend(fontsize=7.5, loc="upper right")
    fig.tight_layout()
    save(fig, path)
def calibration_figure(path, bins, cal):
    shown = ["prior", "lr0.1_ret", "lr0.1_loc", "lr0.1_glb", "rf4_loc"]
    colours = dict(zip(shown, (INK, GOLD, TEAL, "#4d7ea8", RED)))
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    axes[0].plot([.3, .8], [.3, .8], color="#b9c6c1", linestyle=":")
    for name in shown:
        g = bins[bins.model == name]
        axes[0].plot(g.mean_probability, g.up_rate, marker="o", color=colours[name], label=pretty(name))
    axes[0].set(xlim=(.3, .8), ylim=(.3, .8), xlabel="Mean forecast probability (5 equal-count bins)",
                ylabel="Observed up-rate", title="Reliability: forecasts barely spread")
    axes[0].legend(fontsize=7.5, loc="upper left")
    c = cal.set_index("model").loc[shown]
    y = np.arange(len(shown))
    axes[1].barh(y + .18, c.reliability * 1e3, height=.36, color=RED, label="Reliability (lower is better)")
    axes[1].barh(y - .18, c.resolution * 1e3, height=.36, color=TEAL, label="Resolution (higher is better)")
    axes[1].set_yticks(y, [pretty(n) for n in shown], fontsize=8.5)
    axes[1].set(xlabel="× 1000 (uncertainty term = {:.1f})".format(c.uncertainty.iloc[0] * 1e3),
                title="Murphy decomposition of Brier")
    axes[1].legend(fontsize=8, loc="lower right")
    fig.tight_layout()
    save(fig, path)


def cost_figure(path, trading, deflated, pred, net_returns):
    shown = ["prior", "lr0.1_loc", deflated.best_model.iloc[0]]
    shown = list(dict.fromkeys(shown))
    colours = (INK, TEAL, GOLD)
    flat = trading[trading["mode"] == "long_flat"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.3))
    for colour, name in zip(colours, shown):
        g = flat[flat.model == name]
        label = "Buy and hold (= selected prior)" if name == "prior" else pretty(name)
        axes[0].plot(g.cost_bps, g.sharpe_ann, marker="o", color=colour, label=label)
    d = deflated[deflated["mode"] == "long_flat"]
    axes[0].plot(d.cost_bps, d.expected_max_sharpe_ann, color=RED, linestyle="--",
                 label="Expected best of 26 by luck")
    axes[0].set(xlabel="One-way cost (basis points per unit turnover)", ylabel="Annualised Sharpe",
                title="Costs erase the small gross gaps")
    axes[0].legend(fontsize=7.5)
    for colour, name in zip(colours, shown):
        g = pred[pred.model == name]
        net, _ = net_returns(g.probability.to_numpy(), g.next_return.to_numpy(), 10, "long_flat")
        axes[1].plot(pd.to_datetime(g.target_date), np.cumprod(1 + net), color=colour,
                     label="Buy and hold" if name == "prior" else pretty(name))
    axes[1].set(ylabel="Growth of 1 at 10 bp", title="Long/flat wealth, 216 test days")
    axes[1].tick_params(axis="x", labelsize=8, rotation=30)
    axes[1].legend(fontsize=7.5)
    fig.tight_layout()
    save(fig, path)


def table(frame, digits=6, index=False):
    def fmt(x):
        if isinstance(x, (float, np.floating)):
            return "—" if np.isnan(x) else f"{x:.{digits}f}"
        return x
    return frame.map(fmt).to_html(index=index, border=0, escape=True)


def interval(row, scale=1.0, digits=4):
    return f"{row.delta_brier * scale:+.{digits}f} [{row.block_low * scale:+.{digits}f}, {row.block_high * scale:+.{digits}f}]"


def check_claims(meta, summary, perm, deflated, tests, embargo):
    """The prose below states these facts; fail loudly if new results contradict them."""
    assert meta["selected"] == "prior", "Rewrite report: selection changed"
    assert summary["holm_rejections_005"] == 0 and summary["bh_rejections_010"] == 0
    assert summary["dm_raw_p_below_005"] == 0
    assert min(summary["spa_consistent"], summary["reality_check"]) > .10
    assert (perm.p_value > .10).all()
    assert (deflated.deflated_sharpe < .95).all()
    assert (tests.block_low < 0).sum() + (tests.block_low >= 0).sum() == len(tests)
    assert (embargo[embargo.model != "prior"].groupby("model").delta_brier.apply(
        lambda x: (x < 0).all() or (x > 0).all())).all(), "Sign of a candidate flips with embargo"
def render():
    from robustness import COSTS_BPS, DRAWS, MEAN_BLOCK, PERMUTATIONS, net_returns
    out, ext, figs = ROOT / "results", ROOT / "results" / "extended", ROOT / "results" / "figures"
    meta = json.loads((out / "manifest.json").read_text())
    metrics = pd.read_csv(out / "metrics.csv").set_index("model")
    ci = pd.read_csv(out / "intervals.csv")
    folds = pd.read_csv(out / "fold_metrics.csv")
    dev = pd.read_csv(out / "development.csv").groupby("model").brier.mean().sort_values()
    tests = pd.read_csv(ext / "universe_tests.csv")
    summary = json.loads((ext / "summary.json").read_text())
    embargo = pd.read_csv(ext / "embargo.csv")
    cal = pd.read_csv(ext / "calibration.csv")
    bins = pd.read_csv(ext / "calibration_bins.csv")
    trading = pd.read_csv(ext / "trading.csv")
    deflated = pd.read_csv(ext / "deflated_sharpe.csv")
    perm = pd.read_csv(ext / "permutation.csv")
    nulls = pd.read_csv(ext / "null_draws.csv")
    pred = pd.read_csv(ext / "universe_predictions.csv")
    check_claims(meta, summary, perm, deflated, tests, embargo)
    assert (cal.reliability > cal.resolution).all()
    assert (cal[cal.probability_sd >= .01].recal_slope < .5).all()
    plt.rcParams.update(STYLE)
    primary_figures(out, ci, folds, dev)
    universe_figure(figs / "universe.png", tests, summary)
    null_figure(figs / "nulls.png", nulls, summary, perm)
    calibration_figure(figs / "calibration.png", bins, cal)
    cost_figure(figs / "costs.png", trading, deflated, pred, net_returns)

    selected = metrics.loc["selected"]
    local = ci[(ci.model == "local_lr") & (ci.block == 10)].iloc[0]
    simple = ci[(ci.model == "return_only") & (ci.block == 10)].iloc[0]
    best = tests.loc[tests.delta_brier.idxmin()]
    worse = tests[tests.block_low > 0].sort_values("delta_brier")
    better = int((tests.delta_brier < 0).sum())
    min_p = tests.dm_p_one_sided.min()
    bh = summary["buy_and_hold_gross"]
    flat = deflated[deflated["mode"] == "long_flat"].set_index("cost_bps")
    short = deflated[deflated["mode"] == "long_short"].set_index("cost_bps")
    perm_text = "; ".join(f"{pretty(r.model)} p = {r.p_value:.2f}" for r in perm.itertuples())
    first_n = embargo.groupby(["purge", "embargo"]).first_train_n.first()

    main_table = table(metrics.rename(index=LABELS).reset_index().rename(columns={"model": "Policy"}))
    dev_table = table(dev.rename("Mean Brier").to_frame().reset_index().rename(columns={"model": "Candidate"}))
    ci_table = table(ci.replace({"model": LABELS}))
    full = tests.sort_values("delta_brier").assign(model=lambda x: x.model.map(pretty))
    full = full[["model", "brier", "delta_brier", "block_low", "block_high", "dm_stat",
                 "dm_p_one_sided", "holm_p", "bh_q", "auc"]]
    full.columns = ["Candidate", "Brier", "Δ Brier", "95% low", "95% high", "DM t", "p (raw)",
                    "p (Holm)", "q (BH)", "AUC"]
    universe_table = table(full, 4)
    settings = {(0, 0): "No purge", (1, 0): "Purge 1 (primary)", (1, 5): "Purge 1 + embargo 5",
                (1, 20): "Purge 1 + embargo 20"}
    emb = embargo[embargo.model != "prior"].copy()
    emb["setting"] = [settings[(p, e)] for p, e in zip(emb.purge, emb.embargo)]
    emb["cell"] = [interval(r, 1e3, 2) for r in emb.itertuples()]
    emb_table = emb.pivot(index="model", columns="setting", values="cell")[list(settings.values())]
    emb_table.index = [pretty(m) for m in emb_table.index]
    emb_table = emb_table.reset_index().rename(columns={"index": "Candidate"}).to_html(index=False, border=0)
    calv = cal.copy()
    calv.loc[calv.probability_sd < .01, ["recal_intercept", "recal_slope"]] = np.nan
    calv = calv[["model", "brier", "reliability", "resolution", "ece", "probability_sd", "recal_slope"]]
    calv["model"] = calv.model.map(pretty)
    calv.columns = ["Model", "Brier", "Reliability", "Resolution", "ECE", "Forecast SD", "Recal. slope"]
    cal_table = table(calv, 4)
    pick = list(dict.fromkeys(["prior", "lr0.1_loc", "lr0.1_ret", flat.best_model.loc[0]]))
    tv = trading[(trading["mode"] == "long_flat") & trading.cost_bps.isin([0, 10, 25]) & trading.model.isin(pick)]
    tv = tv[["model", "cost_bps", "ann_return", "sharpe_ann", "max_drawdown", "trades", "psr_vs_zero"]].copy()
    tv["model"] = tv.model.map(lambda m: "Buy and hold (selected prior)" if m == "prior" else pretty(m))
    tv.columns = ["Strategy", "Cost (bp)", "Ann. return", "Ann. Sharpe", "Max drawdown", "Trades", "PSR vs 0"]
    trade_table = table(tv, 3)
    dv = deflated.copy()
    dv["best_model"] = dv.best_model.map(pretty)
    dv = dv[["mode", "cost_bps", "best_model", "best_sharpe_ann", "expected_max_sharpe_ann", "deflated_sharpe"]]
    dv.columns = ["Positions", "Cost (bp)", "Best of 26 (ex post)", "Its Sharpe", "Luck benchmark", "Deflated Sharpe"]
    dsr_table = table(dv, 3)
    perm_table = table(perm.assign(model=perm.model.map(pretty)), 5)
    css = """
:root{--ink:#172d39;--muted:#48606b;--teal:#16736d;--teal-soft:#eef3ef;--gold:#ae793b;--red:#a5483f;--paper:#faf9f5;--line:#d5dfda}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif}
p,li,td,th,figcaption{overflow-wrap:break-word}
a{color:#12645f;text-underline-offset:4px}a:focus-visible,summary:focus-visible{outline:3px solid var(--gold);outline-offset:2px}
.wrap{max-width:1100px;margin:0 auto;padding:0 32px}
header{background:linear-gradient(180deg,#eef3ef 0%,var(--paper) 100%);border-bottom:1px solid var(--line);padding:28px 0 56px}
nav{display:flex;flex-wrap:wrap;gap:6px 20px;font-size:14px}nav a{text-decoration:none;font-weight:600}nav a:hover{text-decoration:underline}
.eyebrow{text-transform:uppercase;letter-spacing:.14em;font-size:12px;color:var(--teal);font-weight:700;margin:44px 0 0}
h1{font:normal clamp(40px,8vw,76px)/1.04 Georgia,serif;margin:18px 0 22px;max-width:900px}h1 em{color:var(--teal)}
.lede{font-size:clamp(18px,2.4vw,22px);max-width:820px;margin:0 0 10px}.byline{color:var(--muted);font-size:15px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:14px;margin-top:30px}
.stat{padding:18px 20px;border-top:3px solid var(--teal);background:#fff;border-radius:0 0 10px 10px}
.stat b{display:block;font:34px/1.15 Georgia,serif}.stat span{font-size:14px;color:var(--muted)}
main{padding:36px 0 12px}
section{background:#fff;border:1px solid var(--line);border-radius:14px;padding:32px 36px;margin:0 0 26px}
h2{font:30px/1.2 Georgia,serif;margin:0 0 14px}h2 .n{display:inline-block;min-width:2.1em;color:var(--teal);font-size:.62em;vertical-align:.3em;letter-spacing:.08em}
h3{font-size:18px;margin:26px 0 8px}
.verdict{list-style:none;padding:0;margin:18px 0 0;display:grid;gap:10px}
.verdict li{padding:12px 16px 12px 44px;background:var(--teal-soft);border-radius:10px;position:relative}
.verdict li:before{content:"";position:absolute;left:16px;top:24px;width:14px;height:3px;background:var(--teal)}
.toc{columns:2 260px;column-gap:32px;padding-left:20px;margin:6px 0 0}.toc li{margin:2px 0}
.note,.warn{padding:16px 20px;border-radius:10px;margin:18px 0}.note{background:var(--teal-soft);border-left:4px solid var(--teal)}
.warn{background:#f8f1e6;border-left:4px solid var(--gold)}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,220px),1fr));gap:14px;margin:8px 0 18px}
.steps div{padding:16px;background:var(--teal-soft);border-radius:10px;font-size:15px}
figure{margin:24px 0;padding:14px;border:1px solid var(--line);border-radius:12px;background:var(--paper)}
img{display:block;max-width:100%;height:auto;margin:0 auto}
figcaption{font-size:14px;color:var(--muted);margin-top:10px}figcaption b{color:var(--ink)}
.table{overflow-x:auto;max-width:100%;margin:14px 0;border:1px solid var(--line);border-radius:10px;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}
td,th{text-align:right;padding:9px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
td:first-child,th:first-child{text-align:left}th{background:var(--teal-soft);font-weight:700}tr:last-child td{border-bottom:0}
.small{font-size:14px;color:var(--muted)}code{font-size:.88em;background:var(--teal-soft);padding:1px 5px;border-radius:4px}
pre{font-size:13px;padding:16px 18px;background:var(--teal-soft);border-radius:10px;overflow-x:auto;max-width:100%}
details{border-top:1px solid var(--line);margin-top:12px}summary{cursor:pointer;font-weight:700;padding:12px 0}
footer{padding:12px 0 48px;font-size:14px;color:var(--muted)}
@media(max-width:700px){.wrap{padding:0 18px}section{padding:22px 18px;border-radius:12px}h2{font-size:25px}
table{font-size:13px}td,th{padding:8px 9px}figure{padding:8px}header{padding-bottom:40px}}
"""
    head = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="A reproducible study of next-day market direction: purged walk-forward evaluation, 25-candidate search with Reality Check and SPA tests, calibration, permutation tests and transaction-cost analysis.">
<title>When the baseline wins | Jiayu Yan</title>
<style>{css}</style></head><body>
<header><div class="wrap"><nav aria-label="Navigation"><a href="../../index.html#project-07">Portfolio</a><a href="#finding">Finding</a><a href="#method">Design</a><a href="#results">Primary results</a><a href="#search">Multiple testing</a><a href="#embargo">Embargo</a><a href="#calibration">Calibration</a><a href="#permutation">Permutation</a><a href="#costs">Costs</a><a href="#limits">Limits</a><a href="#reproduce">Reproduce</a><a href="#credit">Authorship</a></nav>
<p class="eyebrow">07 / Financial machine learning / Research extension of Lab 6</p>
<h1>When the<br><em>baseline wins.</em></h1>
<p class="lede">Can recent market returns predict tomorrow’s direction well enough to beat historical class frequency?
In this small historical sample, the locked selection keeps the baseline. Searching {summary['candidates']} forecasters, correcting for
that search, adding embargo gaps, checking calibration, permuting labels and charging trading costs does not change the answer.</p>
<p class="byline">Jiayu Yan · Undergraduate research portfolio · UCI Istanbul Stock Exchange, {meta['source_first']} to {meta['source_last']}</p>
<div class="stats"><div class="stat"><b>{meta['test_rows']}</b><span>out-of-sample trading days in 5 walk-forward blocks</span></div>
<div class="stat"><b>{summary['candidates']}</b><span>candidate forecasters searched against the benchmark</span></div>
<div class="stat"><b>{summary['spa_consistent']:.2f}</b><span>Hansen SPA p-value for “some candidate beats the up-rate”</span></div>
<div class="stat"><b>{flat.deflated_sharpe.loc[0]:.2f}</b><span>deflated Sharpe of the best gross strategy (needs ≥ 0.95)</span></div></div></div></header>
<main class="wrap">
<section id="finding"><h2><span class="n">01</span>The finding</h2>
<p>The historical up-rate wins the three development windows against logistic regression, a decision tree and random forests.
The locked selection policy therefore remains a frequency estimator during the later rolling evaluation, with Brier score
<strong>{selected.brier:.6f}</strong>. Its accuracy is {selected.accuracy:.2%}; that figure alone is misleading because always predicting “up” achieves the same accuracy.</p>
<ul class="verdict">
<li><strong>Primary comparison.</strong> Local logistic regression changes Brier loss by <strong>{local.delta_brier:+.6f}</strong> relative to the up-rate,
pointwise 95% block-bootstrap interval <strong>[{local.low:+.6f}, {local.high:+.6f}]</strong> (lower is better). The return-only ablation
gains {simple.delta_brier:+.6f}, interval [{simple.low:+.6f}, {simple.high:+.6f}].</li>
<li><strong>Searching harder does not help.</strong> {better} of {summary['candidates']} candidates have a lower Brier score than the benchmark; the best,
{html.escape(pretty(best.model))}, by {best.delta_brier:+.6f}. The smallest raw one-sided HAC Diebold–Mariano p-value is {min_p:.2f};
Holm and Benjamini–Hochberg reject nothing. White’s Reality Check p = {summary['reality_check']:.2f}; Hansen’s SPA p = {summary['spa_consistent']:.2f}.</li>
<li><strong>Some candidates are reliably worse.</strong> {len(worse)} tree, forest and boosting variants have block-bootstrap intervals entirely above zero.</li>
<li><strong>No skill hidden in the details.</strong> Every model’s reliability penalty exceeds its resolution credit; label-rotation permutation p-values are {perm_text}.</li>
<li><strong>No trading edge after selection.</strong> The best long/flat rule in hindsight has gross Sharpe {flat.best_sharpe_ann.loc[0]:.2f} versus {bh['sharpe_ann']:.2f}
for buy-and-hold, but its deflated Sharpe ratio is {flat.deflated_sharpe.loc[0]:.2f} and it breaks even at about {summary['best_gross_break_even_bps']:.0f} bp per trade.</li></ul>
<p class="note"><strong>Decision:</strong> retain the simple probabilistic benchmark for this dataset. No trading strategy,
profitability, economic impact, external validation or admissions endorsement is claimed.</p>
<h3>Contents</h3><ol class="toc"><li><a href="#method">Study design and leakage controls</a></li><li><a href="#results">Primary locked comparison</a></li>
<li><a href="#search">25-candidate search and multiple testing</a></li><li><a href="#embargo">Purge and embargo sensitivity</a></li>
<li><a href="#calibration">Calibration and Brier decomposition</a></li><li><a href="#permutation">Permutation test</a></li>
<li><a href="#costs">Transaction costs and deflated Sharpe</a></li><li><a href="#limits">Provenance and limits</a></li></ol></section>
<section id="method"><h2><span class="n">02</span>Time is part of the model</h2>
<div class="steps"><div><strong>01 · Develop</strong><br>First 300 usable rows. Expanding fits before validation starts 150, 200 and 250; 50 validation rows each.</div>
<div><strong>02 · Lock</strong><br>Select the lowest mean development Brier among six candidates, including the historical prior. Never reselect on test results.</div>
<div><strong>03 · Walk forward</strong><br>Refit every 50 rows. Five test blocks: 50, 50, 50, 50 and 16. A one-row purge separates training labels from evaluation.</div>
<div><strong>04 · Stress-test</strong><br>Re-run the same test days with {summary['candidates']} candidates, embargo gaps, calibration, permutations and costs. The lock is not revisited.</div></div>
<p>At an origin after Istanbul close on day <em>t</em>, predict whether the ISE local-currency return on the next observed trading day is positive.
Features are return at <em>t</em> and trailing 5/20-day return means and sample standard deviations.
All rolling features use only the current and previous rows. StandardScaler and PCA are fitted inside each training window.
Every boundary asserts that the last training target date is strictly earlier than the first evaluation origin.</p>
<p>Models: logistic C ∈ {{0.1, 1}}; decision tree depth 3; random forests depth 2 or 4, 200 trees.
Tree models use minimum leaf size 20 and seed {meta['seed']}. Threshold is fixed at 0.5.
The PCA ablation retains two components; all logistic ablations use C=0.1. Hyperparameters and windows
were encoded before the first numerical run, without an independent preregistration.</p>
<p>Secondary comparisons remove all but the current return, compress local features with PCA, add seven
foreign-market returns lagged by one dataset row, and restrict the selected policy to the latest 252 training rows.
Lagging foreign series reduces obvious closing-time leakage; the source does not provide release timestamps or data vintages,
so real-time availability is an assumption, not verified. These comparisons are exploratory; none replaces the locked primary policy.</p>
<figure><img src="results/selection.png" width="1980" height="756" alt="Development Brier comparison and test block performance"><figcaption><b>How to read:</b> left, mean development Brier for each candidate (the prior is lowest); right, test Brier per chronological block. Development selection and later test performance are separate evidence. The final test block is shorter.</figcaption></figure></section>
"""
    assert worse.model.str.match(r"(tree|rf|gbm)").all()
    assert (pred[pred.model == "prior"].probability > .5).all()
    assert ((perm.null_mean > 0) & (perm.observed_delta_brier < perm.null_mean)).all()
    assert .9 < (252 / meta["test_rows"]) ** .5 < 1.2
    shown = ["prior", "lr0.1_ret", "lr0.1_loc", "lr0.1_glb", "rf4_loc"]
    lo_p, hi_p = pred[pred.model.isin(shown)].probability.quantile([.05, .95])
    body = f"""<section id="results"><h2><span class="n">03</span>Primary locked comparison</h2>
<p>Brier score is the primary proper probability loss. Log loss, accuracy and AUC are secondary.
Pooled AUC of the refitted prior can differ from 0.5 because its probability changes between blocks;
within every block the prior's AUC is 0.5. This is not within-block ranking skill.</p>
<div class="table">{main_table}</div>
<figure><img src="results/uncertainty.png" width="1800" height="864" alt="Paired Brier differences with block-bootstrap intervals, all crossing zero"><figcaption><b>How to read:</b> dots are mean Brier differences against the up-rate; bars are pointwise 95% circular block-bootstrap intervals. Negative differences favour the candidate. Intervals are conditional on saved predictions and do not include model-selection or training-sample uncertainty.</figcaption></figure>
<details><summary>Development scores and selection evidence</summary><div class="table">{dev_table}</div></details>
<details><summary>Robustness: block lengths 5, 10 and 20</summary><p class="small">4,000 paired resamples at each block length; seed fixed. Pointwise intervals are not multiplicity-adjusted.
Stationarity within the evaluation period is approximate. Zero-width intervals for “selected” are an identity: it selected the same prior, not certainty about future performance.</p><div class="table">{ci_table}</div></details>
<p class="small"><a href="results/predictions.csv">Prediction-level CSV</a> · <a href="results/splits.csv">Time boundaries</a> · <a href="results/metrics.csv">Metrics</a> · <a href="results/manifest.json">Source hash &amp; environment</a></p></section>
<section id="search"><h2><span class="n">04</span>Searching {summary['candidates']} candidates, then paying for the search</h2>
<p>Trying many forecasters and reporting the best one inflates apparent skill. The second stage therefore fits a deliberately broad universe on the same
{summary['test_origins']} test days and the same purged expanding windows: logistic regression with C ∈ {{0.01, 0.1, 1, 10}} on three feature sets
(return only, local, local + lagged foreign); depth-3 trees, depth-2 and depth-4 random forests and depth-2 gradient boosting on local and global features;
PCA + logistic; two trailing-252 logistic variants; a constant 0.5; and the up-rate conditional on today’s sign. The benchmark is the historical up-rate.</p>
<p>For each candidate <em>k</em> the loss differential is <code>d<sub>k,t</sub> = Brier<sub>prior,t</sub> − Brier<sub>k,t</sub></code>, so positive values favour the candidate.
Three layers of inference are reported:</p>
<ul><li><strong>Per-candidate:</strong> one-sided Diebold–Mariano tests with a Newey–West (Bartlett, lag {int(tests.hac_lag.iloc[0])}) variance, then Holm (family-wise) and Benjamini–Hochberg (false discovery rate) adjustment across all {summary['candidates']}.</li>
<li><strong>White’s Reality Check:</strong> the maximum mean differential against its recentred stationary-bootstrap null.</li>
<li><strong>Hansen’s SPA:</strong> the studentised version, which is less sensitive to poor, noisy candidates; lower, consistent and upper p-values bracket the recentring choice.</li></ul>
<p>Both bootstraps use the Politis–Romano stationary bootstrap with mean block {MEAN_BLOCK} and {DRAWS:,} draws.
Results: {better} candidates have lower mean Brier than the benchmark, none with raw one-sided p &lt; 0.05 (minimum {min_p:.2f}).
Holm and BH rejections: {summary['holm_rejections_005']} and {summary['bh_rejections_010']}.
Reality Check p = <strong>{summary['reality_check']:.3f}</strong>; SPA p (lower / consistent / upper) =
<strong>{summary['spa_lower']:.3f} / {summary['spa_consistent']:.3f} / {summary['spa_upper']:.3f}</strong>.</p>
<figure><img src="results/figures/universe.png" width="1600" height="1312" alt="Forest plot of 25 candidate Brier differences; none is reliably better than the up-rate and five are reliably worse"><figcaption><b>How to read:</b> one row per candidate, sorted by mean difference. Bars crossing the dashed zero line are indistinguishable from the benchmark; red bars lie entirely on the worse side. Intervals here are pointwise; the SPA and Reality Check p-values are the search-adjusted evidence.</figcaption></figure>
<details><summary>All {summary['candidates']} candidates: scores, intervals and adjusted p-values</summary><div class="table">{universe_table}</div></details></section>
<section id="embargo"><h2><span class="n">05</span>Purge and embargo sensitivity</h2>
<p>The label for origin <em>t</em> is the return on <em>t</em>+1, so the last training row before a test block shares its target day with the first test origin.
The primary design purges that row. Trailing 20-day features also overlap across the boundary, so an additional embargo drops 5 or 20 more rows before each block.
For comparison, “No purge” keeps the boundary row. First-fold training sizes: {first_n.loc[(0, 0)]}, {first_n.loc[(1, 0)]}, {first_n.loc[(1, 5)]} and {first_n.loc[(1, 20)]} rows.</p>
<div class="table">{emb_table}</div>
<p class="small">Cells are Brier difference versus the up-rate fitted under the same gap, × 1000, with pointwise 95% circular-block intervals (block 10).
No candidate changes sign across the four settings. In this sample, leakage through the boundary is not what keeps the models near the benchmark.</p></section>
<section id="calibration"><h2><span class="n">06</span>Calibration and Brier decomposition</h2>
<p>A Brier score can hide two different failures: probabilities that are miscalibrated and probabilities that do not separate up days from down days.
The Murphy decomposition on five equal-count bins writes Brier = reliability − resolution + uncertainty (+ a small within-bin residual).
For every model shown, reliability (the miscalibration penalty) exceeds resolution (the separation credit), so none improves on the uncertainty term
of {cal.uncertainty.iloc[0]:.4f}. That term uses the test-period up-rate and is not itself an attainable forecast.</p>
<figure><img src="results/figures/calibration.png" width="1760" height="704" alt="Reliability diagram and Murphy decomposition; forecast probabilities cluster near the base rate"><figcaption><b>How to read:</b> left, points on the dotted diagonal would be perfectly calibrated; 90% of these forecasts lie between {lo_p:.2f} and {hi_p:.2f}. Right, red bars are penalties and teal bars credits, both × 1000.</figcaption></figure>
<div class="table">{cal_table}</div>
<p class="small">Recalibration slope is the coefficient of an unpenalised logistic fit of the outcome on logit(probability); 1 is ideal, 0 means forecast variation carries no information,
negative means it points the wrong way. It is omitted (—) where the forecast standard deviation is below 0.01, because the slope is then driven by a few distinct values.</p></section>
"""
    tail = f"""<section id="permutation"><h2><span class="n">07</span>Permutation test: refit on scrambled labels</h2>
<p>A bootstrap of saved losses treats the fitted models as fixed. The permutation test instead asks whether the whole pipeline, including refitting,
would do as well when the link between features and labels is broken. In each of {PERMUTATIONS} draws, every training window’s labels are
rotated by a random offset of at least 20 rows and the logistic models are refitted; test features and test labels are untouched.
Rotation preserves the base rate (so the benchmark is unchanged) and the autocorrelation of the label series.
The p-value is the share of draws, with the usual +1 correction, whose Brier difference is at least as favourable as the real one.</p>
<figure><img src="results/figures/nulls.png" width="1760" height="672" alt="SPA bootstrap null distribution and label-rotation permutation null distributions with observed statistics inside the bulk"><figcaption><b>How to read:</b> left, the SPA null of the best studentised gain with the observed value in red; right, permutation nulls of the Brier difference (× 1000) with observed values dashed. Observed values inside the bulk mean the real labels give no detectable advantage.</figcaption></figure>
<div class="table">{perm_table}</div>
<p class="small">Under rotation the refitted logistic models are usually worse than the benchmark (null means above zero), which shows the cost of fitting noise.
The real-label models do somewhat better than their nulls, but not by enough to separate from them ({perm_text}).</p></section>
<section id="costs"><h2><span class="n">08</span>Transaction costs and the deflated Sharpe ratio</h2>
<p>A probability forecast becomes a trading rule by going long when <em>p</em> &gt; 0.5 (long/flat) or long/short around 0.5. Positions are taken at the origin close,
held for the next return and charged a one-way cost per unit change in position, starting flat. Because the selected prior’s probability exceeds 0.5 in every block,
it is identical to buy-and-hold: gross annualised return {bh['ann_return']:.1%}, Sharpe {bh['sharpe_ann']:.2f}, maximum drawdown {bh['max_drawdown']:.1%} over 216 days.</p>
<div class="table">{trade_table}</div>
<p>Choosing the best of 26 rules after seeing the results is itself a search. The deflated Sharpe ratio (Bailey &amp; López de Prado, 2014) compares the winner with
the Sharpe ratio expected from the best of 26 zero-skill rules, given the dispersion of the 26 observed Sharpe ratios, and corrects for skewness and fat tails.
Values below 0.95 mean the winner is not distinguishable from luck at the 5% level. At zero cost the long/flat winner has deflated Sharpe {flat.deflated_sharpe.loc[0]:.2f};
long/short {short.deflated_sharpe.loc[0]:.2f}. At 10 bp they fall to {flat.deflated_sharpe.loc[10]:.2f} and {short.deflated_sharpe.loc[10]:.2f}.</p>
<figure><img src="results/figures/costs.png" width="1760" height="688" alt="Annualised Sharpe versus trading cost and wealth curves at 10 basis points"><figcaption><b>How to read:</b> left, net Sharpe falls with cost for active rules and stays flat for buy-and-hold; the red dashed line is the Sharpe expected from the luckiest of 26 skill-free rules. Right, growth of one unit at 10 bp. Costs tested: {", ".join(str(c) for c in COSTS_BPS)} bp.</figcaption></figure>
<details><summary>Deflated Sharpe at every cost level</summary><div class="table">{dsr_table}</div></details>
<p class="warn"><strong>Not a strategy.</strong> Execution at the same close used to form the signal, no bid–ask spread, slippage, borrow cost or capacity limits, and simple-return compounding of
the source’s return columns are all simplifying assumptions. 216 days give a Sharpe ratio standard error of roughly 1 in annualised units.</p></section>
<section id="limits"><h2><span class="n">09</span>Data provenance &amp; limits</h2>
<p>Akbilgic, O. (2013). <em>ISTANBUL STOCK EXCHANGE</em> [Dataset]. UCI Machine Learning Repository.
<a href="https://doi.org/10.24432/C54P4J">doi:10.24432/C54P4J</a>.
The <a href="https://archive.ics.uci.edu/dataset/247/istanbul+stock+exchange">UCI dataset page</a> states
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>, verified 2026-10-29.
The original provider organized returns from imkb.gov.tr and finance.yahoo.com around Istanbul working days.</p>
<p>The workbook contains {meta['source_rows']} dated rows from {meta['source_first']} to {meta['source_last']}.
The catalogue prose says “Jun 5, 2009”; the workbook begins January 5, 2009. This study follows the parsed workbook and records that discrepancy.
Nineteen warm-up rows and one final row without a next-day label are excluded, leaving {meta['usable_rows']} rows.
The two columns named ISE are read positionally as local and USD returns; only the first is the target.
No missing numeric observations or duplicate dates are accepted. Inputs are downloaded into an ignored cache rather than redistributed.</p>
<p>Limitations: one market, approximately two years, only {meta['test_rows']} test days, no modern regime,
no corporate-action or price-feed audit, and limited power. The final 16-day block is especially unstable.
The 25-candidate universe was defined by the author in a single pass; the SPA, Reality Check and deflated Sharpe corrections cover that universe only,
not any unrecorded exploration. All bootstraps assume approximate stationarity of loss differentials; the permutation test covers the logistic models only.
Additional markets and a prospective evaluation would be required before generalizing. The original paper is cited as dataset context;
this experiment is not a reproduction of its RBF forecasting model.</p></section>
"""
    files = ["universe_predictions", "universe_tests", "embargo", "calibration", "calibration_bins",
             "trading", "deflated_sharpe", "permutation", "null_draws"]
    links = " · ".join(f'<a href="results/extended/{n}.csv">{n}.csv</a>' for n in files)
    end = f"""<section id="reproduce"><h2><span class="n">10</span>Reproduce and challenge the result</h2>
<p>Python {meta['python']}; use an isolated environment and the project-specific pins. Run the following from this project directory:</p>
<pre>python -m pip install -r requirements.txt
python run.py
python -m unittest discover -s tests -v
python verify.py</pre>
<p>The first run downloads the UCI workbook; later runs reuse the ignored cache. <code>run.py</code> writes the primary tables, then
<code>robustness.py</code> writes the second-stage tables and <code>render.py</code> rebuilds the figures and this page; a full run takes one to two minutes on a laptop.
Verification recomputes every saved metric and interval, development selection, all universe scores, HAC tests, Holm/BH adjustments, Reality Check and SPA p-values,
calibration terms, trading and deflated-Sharpe tables from saved predictions; checks the source SHA-256; and compares a fresh complete rerun against all committed tables.
Tests perturb future inputs to detect feature look-ahead and check each statistical routine on synthetic data with known answers.</p>
<details><summary>Second-stage output files</summary><p class="small">{links} · <a href="results/extended/summary.json">summary.json</a></p></details>
<p><a href="https://github.com/jiayuyan117/academic-portfolio/tree/main/projects/07-market-direction">Code and reproducibility files on GitHub</a></p></section>
<section id="credit"><h2><span class="n">11</span>Course origin &amp; authorship</h2>
<p>This project grows out of Lab 6, “Traditional Machine Learning in Financial Data Analysis.”
The course lab covered next-day direction classification, logistic/tree/forest models, chronological splitting, training-only scaling, K-means/PCA and five exercises, which Jiayu Yan completed.</p>
<p>This public extension uses a new implementation and a different, openly licensed dataset.
The first-stage extension adds development-only selection including the baseline, purged rolling evaluation,
probability losses, feature ablations, block-bootstrap sensitivity, reproducibility tests and this English report.
The second stage adds the 25-candidate search with Reality Check and SPA, embargo sensitivity, calibration diagnostics, the permutation test and the cost and deflated-Sharpe analysis.</p>
<p>Author: Jiayu Yan / 闫佳玉. AI tools were used for coding support and English editing. The second-stage robustness module was written with substantial AI coding assistance;
its numbers are generated by the scripts, recomputed by <code>verify.py</code> and covered by unit tests. The original submission remains private; neither the course code nor the course dataset is included because redistribution permission was not established.</p>
<p>Original implementation is covered by the repository's MIT license; the source dataset remains CC BY 4.0.
This is an undergraduate portfolio research extension, not a peer-reviewed publication.</p></section>
</main><footer class="wrap">Jiayu Yan · Evidence before complexity · <a href="../../index.html">Return to portfolio</a></footer></body></html>"""
    (ROOT / "report.html").write_text(head + body + tail + end, encoding="utf-8")


if __name__ == "__main__":
    render()

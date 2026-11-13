# China's New Energy Vehicle Transition, 2015–2025

**Author: 闫佳玉 / Jiayu Yan**

**Turning eleven years of public industry statistics into a reproducible, caveat-explicit analysis**

`Python` · `pandas` · `matplotlib` · `scipy` · `bilingual figure sets` · `7 tables, 16 descriptive figures` · `out-of-sample forecast backtest` · `exact origin bootstrap` · `profile-likelihood ceiling sets`

---

## Decision brief

**Question:** What do national statistics establish about the NEV transition,
how reliably could its pace have been forecast, and are the statistics
sufficient to support a charging-investment assessment?

**Data and method:** Seven compiled tables, explicit source and denominator
reconciliation, bilingual descriptive figures, and a rolling-origin backtest of
the market-sizing models an analyst would typically use. No investment-return
model is built.

**Finding and implication:** NEVs reach 47.9% of 2025 all-vehicle sales including
exports (50.8% on a domestic basis). Every trend model **under-forecast** the
transition out of sample on average, and the S-curve ceiling, the assumption that decides
a market-size estimate, moved from 6% to 100% to 54% as data arrived. A
robustness layer shows the under-forecast is concentrated in the 2020 and 2021
origins, that no model ranking survives resampling of the five origins, and that
an approximate 95% ceiling set still reached 100% at every origin up to 2024. Sizing
should be presented as ceiling scenarios and updated yearly, not as one curve.
The charging-series break prevents a continuous cross-break comparison.

**Next evidence needed:** Local demand, connector power, utilization, electricity
and site costs would be needed before evaluating capacity or returns. No investment
was implemented, and no ROI or measured emissions reduction is claimed.

## Headline

Between 2015 and 2025 China's NEV sales grew roughly **50×**, from 0.33 to 16.49
million units, and NEV share of all-vehicle sales including exports went from
**1.3% to 47.9%**.
The more interesting findings are the ones that run against the simple story:

- **Charging counts have a 2025 statistical break.** EVCIPA historical counts and
  NEA's 2025 connector snapshot use different reporting scopes. Cross-break ratios
  cannot establish continuous growth or public-charging accessibility.
- **Battery chemistry reversed.** LFP went from 40% of installed capacity in 2018
  to **81%** in 2025 within the LFP + ternary subtotal.
- **Powertrain shares vary over time.** PHEV share of the BEV + PHEV subtotal
  rose from 17% in 2021 to **36%** in 2025, but fell **4.42 percentage points**
  in the latest year. This covers all vehicle types, excluding fuel-cell vehicles.
- **Export mix changed.** NEVs went from approximately 7% in 2020 to **37%**
  of China's vehicle exports in 2025.

![Dashboard](charts_en/08_dashboard.png)

## Could the pace have been forecast? An out-of-sample backtest

A market-sizing deck usually extrapolates a trend. `src/market_backtest.py`
tests how well that would have worked here. At each origin year 2020–2024, a
model sees 2015 up to the origin only and forecasts every later year to 2025:
15 genuine out-of-sample forecasts per model.

| Model | MAE, all horizons (pp) | MAE, 1 year ahead (pp) | Mean error (pp) | 2025 forecast made in 2021 |
| --- | ---: | ---: | ---: | ---: |
| Naive (last value) | 20.1 | 8.5 | −20.1 | 13.4% |
| Linear trend, last 3 years | 13.2 | **4.2** | −10.7 | 29.6% |
| S-curve, fitted ceiling | 13.4 | 5.1 | −7.0 | 47.2% |
| S-curve, ceiling fixed at 50% | **10.5** | 4.3 | −10.0 | 34.8% |
| S-curve, ceiling fixed at 70% | 11.1 | 5.1 | −6.3 | 41.0% |
| S-curve, ceiling fixed at 100% | 12.7 | 6.8 | −3.1 | 47.2% |

Actual 2025 share: **47.9%**. Three findings matter for a sizing decision:

- **Every model under-forecast on average.** Pooled mean errors are all negative;
  the transition ran ahead of every extrapolation tried. The robustness layer
  below shows this is mostly the 2020 and 2021 origins (see the per-origin table).
- **The ceiling is not identified until after the inflection.** The fitted
  S-curve ceiling was **6%** at the 2020 origin, hit the **100%** bound at 2021
  and 2022, then fell to **52%** and **54%** at 2023 and 2024. The 2021 S-curve's
  near-exact 2025 forecast came from a ceiling stuck at its bound, not from the
  data pinning it down.
- **The best rule depends on the horizon.** A three-year linear trend is the
  most accurate one year ahead (4.2 pp); fixed-ceiling S-curves do better over
  longer horizons. With five origins and one five-year forecast, these errors
  describe this history, not a general accuracy claim.

The denominator also moves the answer. On a domestic basis (sales minus
exports, using the export table) the 2025 share is **50.8%**, not 47.9%; the gap
was **4.4 pp** in 2024. Domestic charging demand should be sized on the
domestic basis.

![Forecast backtest](results/09_forecast_backtest.png)

**Implication:** present NEV market size as scenarios under stated ceilings,
re-fitted each year, with the domestic and export bases kept separate. A single
fitted curve would have given a 2020 analyst a 6% ceiling.

## How far can the backtest be trusted? Robustness layer

`src/forecast_robustness.py` (run automatically by the backtest) re-scores the
same 2020–2024 origins with four added models and asks which conclusions
survive. Forecasts from one origin share a fit, so the **origin** is the
resampling unit: all 5⁵ = 3,125 origin resamples are enumerated (no random
seed), and exact sign-flip tests use all 2⁵ sign patterns. With five origins
the smallest attainable two-sided p-value is **0.0625**, so no comparison here
can reach p < 0.05. That limit is itself a finding about the evidence.

| Model (reference: 3-year linear trend) | MAE (pp) | 95% origin-bootstrap interval | MAE minus reference, 95% interval | Origins with negative mean error |
| --- | ---: | ---: | ---: | ---: |
| S-curve, ceiling fixed at 50% | **10.5** | 2.1–17.0 | −4.1 to −0.2 | 4 of 5 |
| S-curve, ceiling fixed at 70% | 11.0 | 5.0–16.7 | −5.0 to 2.9 | 2 of 5 |
| S-curve, ceiling fixed at 100% | 12.7 | 5.8–18.0 | −6.2 to 9.4 | 2 of 5 |
| Linear trend, last 3 years | 13.2 | 2.5–21.1 | — | 2 of 5 |
| S-curve, fitted ceiling | 13.4 | 2.7–22.1 | −5.6 to 7.0 | 4 of 5 |
| *Added:* equal-weight combination of the four data-fitted models | 13.6 | 4.4–21.5 | −3.6 to 5.2 | 2 of 5 |
| *Added:* Gompertz, fitted ceiling | 13.7 | 3.2–21.5 | 0.2 to 1.1 | 2 of 5 |
| *Added:* drift (mean annual change) | 15.5 | 6.3–21.3 | −0.2 to 4.7 | 5 of 5 |
| *Added:* logit trend, last 3 years | 16.0 | 4.9–23.9 | −4.8 to 14.3 | 1 of 5 |
| Naive (last value) | 20.1 | 12.1–24.6 | 2.9 to 10.2 | 5 of 5 |

What this changes:

- **The headline "every model under-forecast" needs qualifying.** Pooled mean
  errors are all negative, but only the naive and drift rules under-forecast at
  all five origins (sign-flip p = 0.0625, the minimum possible). Every fitted
  model under-forecast from the 2020 origin by 19.8–26.0 pp. From the 2022 origin,
  every fitted model *over*-forecast: the fitted S-curve by +16.1 pp, the linear
  trend by +5.0 pp. The pooled bias is mostly the 2021–2022 acceleration.
- **No model ranking is established.** The 50%-ceiling S-curve had the lowest
  MAE and beat the reference in 98.7% of origin resamples, but its paired
  sign-flip p is 0.44, and it is the best of three fixed ceilings tried, so part
  of its edge is selection. Naive is reliably worst (interval 2.9 to 10.2 pp above the reference).
  The combination of models did not beat the linear trend (13.6 vs 13.2 pp).
- **The ceiling was not identified until 2025.** An approximate 95%
  profile-likelihood set (F-threshold, assumes i.i.d. fit errors) included a
  100% ceiling at every origin from 2020 to 2024. Its lower bound rose from 5.5%
  to 41%. Only with 2025 data does the set close, at **48%–81%** (free fit 56.9%).
  Leaving one year out moves the fitted ceiling across 40–100% at the 2023 origin,
  49.5–73.6% at 2024 and 54.2–61.0% at 2025.
- **Window choice is a real degree of freedom.** A 2-year linear window has a lower
  pooled MAE (11.6 pp) but a higher one-year-ahead MAE (4.7 vs 4.2 pp) than the
  3-year window. On the logit scale the 5-year window is best (12.7 pp).

![Ceiling identification](results/robustness/10_ceiling_identification.png)

![Model comparison with origin-bootstrap intervals and per-origin bias](results/robustness/11_model_comparison.png)

**Scenarios, not forecasts.** Refitted on 2015–2025, the models give a 2028 share
from **47.7%** (S-curve at the 48% lower edge of the ceiling set) to **79.9%**
(100% ceiling). These projections are unvalidated
(`results/robustness/scenarios_2026_2028.csv`). The domestic-basis series
starts in 2020 and is too short to backtest separately.
## Why this project exists

Macro industry narratives are easy to assert and hard to check. The aim here was
to take a familiar claim — "China electrified its car market" — and rebuild it
from published statistics in a way a reader can audit line by line: which series,
which definition, which denominator, and which numbers are *mine* rather than
official.

## The analytical discipline

| Issue | How it is handled |
| --- | --- |
| Sales shares use different denominators | The 2025 47.9% uses CAAM **all-vehicle sales including exports**, not domestic sales or registrations |
| Charging has a 2025 statistical break | Figures separate the 2025 NEA snapshot from 2020–2024 EVCIPA counts |
| Battery subtotals differ from the full market | Shares use LFP + ternary; the residual is unallocated, not verified as other chemistries |
| Carbon impact is not an official statistic | 1.5 t CO₂ per vehicle-year is an author-selected assumption, not measured avoided emissions or a life-cycle assessment |
| Export figures vary by basis | Historical scope and kit coverage are not fully verified; rounded inputs remain labelled |

The [source audit](../../docs/NEV_SOURCE_AUDIT.md) records corrections and unresolved
definitions. Field-level provenance contains 21 `verified_external`, 93
`compiled_from_coursework`, 2 `needs_verification` observations and 1 `assumption`.
Headline endpoint comparisons describe the compilation, not a fully verified series.

Every derived indicator — new-vehicle penetration, vehicles per charger,
chemistry share, PHEV share, export share — is computed in code from the source
tables, not copied from a press release.

## Figures

English set (`charts_en/`, built by `src/build_figures_en.py`):

| | |
| --- | --- |
| ![Sales and penetration](charts_en/01_sales_and_penetration.png) | ![Fleet vs charging](charts_en/02_fleet_vs_charging.png) |
| ![Charger mix](charts_en/03_charger_mix.png) | ![Battery chemistry](charts_en/04_battery_chemistry.png) |
| ![Powertrain mix](charts_en/05_powertrain_mix.png) | ![Exports](charts_en/06_exports.png) |

The scenario estimate is kept visually separate because it combines fleet counts
with an assumed emissions factor:

![Carbon scenario](charts_en/07_carbon_scenario.png)

A Chinese figure set (`charts/`, built by `src/nev_visualization.py`) is included.
Chinese/English slide decks (`presentation/`) are historical course deliverables;
their embedded figures and narrative are not the current findings.

## Reproduce

```bash
pip install -c ../../constraints.txt -r requirements.txt
python src/nev_visualization.py   # writes data/*.csv and the Chinese charts/
python src/build_figures_en.py    # rebuilds tables and writes charts_en/
python src/market_backtest.py     # writes results/ and results/robustness/, then results/manifest.json
python src/data_pipeline.py --check-outputs --check-figures
python -m unittest discover -s tests -v
```

No network access is required. Both renderers use `src/data_pipeline.py` and
validated inputs from `data/source/` to regenerate the seven derived CSVs.
The backtest tests confirm that changing any value after an origin leaves that
origin's forecasts unchanged, for the original and the added models. They also
check that the extended run reproduces the original six models exactly and that
`results/manifest.json` matches the SHA-256 of every result file and both inputs.
The robustness layer has no random component: it enumerates all origin resamples
and sign patterns.
Strict source verification (`python src/data_pipeline.py --require-verified`)
intentionally fails while unresolved source records remain.

## Contents

- `data/` — the seven compiled tables (CSV, Chinese column names)
- `results/` — backtest forecasts and errors, fitted ceilings, denominator table, figure, `manifest.json`
- `results/robustness/` — added models, bootstrap intervals, sign-flip tests, ceiling profile and jackknife, window ablation, 2026–2028 scenarios, two figures
- `charts_en/` — English figure set, 300 dpi
- `charts/` — Chinese figure set, 300 dpi
- `src/build_figures_en.py` — English renderer
- `src/nev_visualization.py` — Chinese renderer
- `src/market_backtest.py` — rolling-origin forecast backtest
- `src/forecast_robustness.py` — robustness layer and result manifest (called by the backtest)
- `src/data_pipeline.py` — shared validation and derived indicators
- `data/source/` — source observations, assumptions and field-level provenance
- `docs/DATA_SOURCES.zh-CN.md` — compiled tables and candidate citations; see the source audit for verification status
- `docs/STORY.md`, `docs/PROJECT_PROFILE.zh-CN.md` — narrative framing
- `presentation/` — historical bilingual decks

## Provenance and limitations

The compilation draws on industry statistics with verification status recorded
per observation. This analysis contains no causal estimate of policy
effects; the carbon figure is a scenario rather than a measurement. The backtest
uses the compiled series as published, including its unverified records.
The robustness statistics rest on five forecast origins and 11 annual points;
intervals and p-values describe this history, and the 2026–2028 scenarios are
not validated forecasts.
Author: 闫佳玉 / Jiayu Yan. AI tools were used for coding support and English editing; the author reviewed and verified all code, results and conclusions. Original materials are retained for comparison.

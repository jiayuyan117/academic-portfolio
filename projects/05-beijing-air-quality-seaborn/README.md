# Beijing PM2.5, 2010–2014

**Author: 闫佳玉 / Jiayu Yan**

**Observed-hour associations, an explicit audit of missing-data policy, and an out-of-sample next-day alert test**

`Python` · `Seaborn` · `statsmodels` · `43,824 hourly observations` · `rolling-origin validation` · `calibration` · `13 figures`

---

## Headline

Across five years, **48.5% of observed hourly readings** were above 75 µg/m³
and **7.3%** were above 250 µg/m³. These are hourly comparisons with reference
values used for daily air-quality assessment, **not daily compliance rates**.

Cumulated wind speed has a stronger marginal rank association with PM2.5
than temperature in this sample:

| Driver | Spearman ρ with PM2.5 |
| --- | ---: |
| **Cumulated wind speed** | **−0.360** |
| Dew point | +0.300 |
| Pressure | −0.142 |
| Temperature | **+0.011** |

Median PM2.5 in the lowest cumulated-wind-speed decile is **107 µg/m³**
against **17 µg/m³** in the highest — a **6.3×** difference.
The source's `Iws` field measures cumulated wind speed, not instantaneous wind.
By wind direction, northwesterlies run a
median of **31 µg/m³** against **98** in calm or variable hours.

![Ventilation](figures/03_ventilation_wind_speed.png)

## Two decisions that changed the conclusions

### 1 · Most of the missing data should not be imputed

2,067 PM2.5 hours are absent, spread over 214 gaps. The median gap is one hour —
but the longest is **155 consecutive hours**, and **1,341 hours sit inside gaps
longer than a day**. Linear interpolation across a six-day gap draws a smooth
ramp through what may have been an entire haze episode, then feeds that invented
shape into every correlation downstream.

The policy audit constructs a separate series filling gaps of **≤3 hours**
(176 hours, 0.4% of the series) and leaving **1,891 hours missing**.
That candidate series is **not used in the headline analysis**: every pollution
distribution, correlation and conditional summary uses the original observed
values, excluding all **2,067 missing hours** (41,757 observed hours).
The gap figure evaluates what a limited imputation policy would permit.

![Gap audit](figures/01_missing_data_gap_audit.png)

### 2 · The temperature finding was an artefact of the statistic

Temperature gives Pearson *r* = **−0.091** but Spearman ρ = **+0.011**.
Both are small. Their different signs motivate examining the conditional
shape; a sign disagreement alone does not establish non-monotonicity.

Binning temperature and plotting conditional medians shows why: PM2.5 rises and
falls twice across the temperature range, with local maxima near 0 °C and near
25 °C and the cleanest air at both extremes. That is a shape no single
coefficient can carry.

![Pearson vs Spearman](figures/05_pearson_vs_spearman.png)

![Temperature shape](figures/06_temperature_shape.png)

## Structure in time

Two cycles run at once — a winter heating season and a daily swing that bottoms
out in early afternoon and peaks after midnight. February and October are the
worst months; mid-afternoon is the cleanest hour in every month.

![Season and hour](figures/07_season_hour_heatmap.png)

## From association to a decision: a next-day alert

The associations above suggest a decision rule, so the question becomes testable:
at the end of day *d*, should an operations team issue an alert for day *d*+1?
An **alert day** has a daily mean above 75 µg/m³, the GB 3095-2012 grade II
*daily* limit, applied here on the time scale it defines. Daily means need at
least 20 valid hours; nothing is interpolated.

- **Strict temporal split:** fit on 2010–2012, choose the alert threshold on
  2013, evaluate once on 2014 (349 test days, 181 alert days).
- **Baseline:** two-state persistence, P(alert tomorrow | alert today), fitted
  on the training years.
- **Model:** logistic regression on day-*d* observations only (PM2.5 level and
  evening trend, cumulated wind, dew point, pressure change, temperature, wind
  category, season).
- **Decision cost:** a missed alert day is assumed to cost 3× a false alarm;
  the threshold is chosen on 2013 to minimize that cost.
- **Uncertainty:** paired moving-block bootstrap over test days (7-day blocks,
  2,000 resamples).

| 2014 test year | AUC | Brier | Alert days caught | False alarms | Cost / day vs persistence (95% CI) |
| --- | ---: | ---: | ---: | ---: | --- |
| Persistence (baseline) | 0.679 | 0.218 | 181 / 181 | 168 | — |
| **Logistic, today's data** | **0.878** | **0.150** | 174 / 181 | **103** | **−0.126 [−0.195, −0.066]** |
| Logistic + perfect weather forecast | 0.934 | 0.108 | 168 / 181 | 48 | −0.232 [−0.315, −0.143] |

At the assumed 3:1 cost, the cost-optimal persistence rule degenerates to
*alert every day*: it catches every alert day but raises 168 false alarms.
The model keeps 96% of the catches and removes 65 of those false alarms.
Its advantage holds for every assumed cost ratio from 1:1 to 10:1, with the
threshold re-chosen on 2013 each time.

The third row adds the **observed** next-day meteorology. The dataset has no
archived weather forecasts, so this is an upper bound on what a forecast could
add, not a deployable model. The gap between rows two and three (55 fewer false
alarms) is the case for buying or integrating a weather-forecast feed.

![Next-day alert](figures/08_next_day_alert.png)

## Stress-testing the alert model

One test year is one draw. `src/alert_validation.py` (run by `alert_model.py`)
asks whether the result survives harder scrutiny. Every number below is in
`outputs/alert_validation.json` and the CSV tables `outputs/09`–`16`.

**Design.** Expanding-window rolling origin: for each test year *T* in
2012–2014, fit on 2010…*T*−2, choose the threshold on *T*−1, test on *T*.
The 2014 fold is the headline split above, and a test checks that it
reproduces those numbers exactly. Pooled out-of-sample: **1,037 test days,
51.2% alert days**. Intervals are 95% moving-block bootstrap (7-day blocks,
resampled within each test year, paired across rules, 2,000 resamples).

**Stronger baselines.** Two-state persistence is a weak reference, so three
more were added: a constant base rate and a monthly climatology, both fitted
on the training years, and a logistic "continuous persistence" model on
today's log PM2.5 alone. The last one asks whether the weather features add
anything beyond the pollution level itself.

| Pooled 2012–2014 | Brier (95% CI) | Brier skill vs base rate | AUC (95% CI) | False alarms | Missed | Cost / day at 3:1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base rate | 0.252 | 0 | 0.493 | 506 | 0 | 0.488 |
| Monthly climatology | 0.282 [0.269, 0.297] | −0.120 | 0.465 | 493 | 13 | 0.513 |
| Persistence | 0.226 [0.216, 0.235] | 0.101 | 0.651 | 506 | 0 | 0.488 |
| Logistic, PM level only | 0.212 [0.201, 0.222] | 0.158 | 0.722 [0.695, 0.753] | 388 | 21 | 0.435 |
| **Logistic, today's data** | **0.163 [0.149, 0.176]** | **0.354 [0.301, 0.406]** | **0.849 [0.827, 0.871]** | **289** | **29** | **0.363 [0.321, 0.405]** |
| + perfect weather forecast (upper bound) | 0.122 [0.109, 0.136] | 0.516 | 0.916 | 196 | 26 | 0.264 |

- **The ranking holds in every test year.** Cost per day for the same-day
  model is 0.360 / 0.373 / 0.355 in 2012 / 2013 / 2014, against
  0.498 / 0.485 / 0.481 for persistence. Pooled, it is 0.125 lower
  (95% CI 0.083–0.165); the single-year 2014 estimate was 0.126.
- **The other same-day features add to the pollution level.** Against the
  PM-only model (daily mean only) the
  same-day model lowers Brier by 0.049 [0.034, 0.064] and cost by 0.072
  [0.026, 0.116] per day.
- **Monthly climatology is worse than a constant** (Brier +0.030
  [0.019, 0.044] versus the base rate): month-level alert rates from earlier
  years do not carry over. Brier skill is therefore reported against the
  base rate.
- **At 3:1, persistence and the base rate both reduce to "alert every day"**,
  which is why their costs coincide.

![Rolling-origin validation](figures/validation/09_rolling_origin.png)

### Calibration

Binned reliability is reasonable (reliability term 0.006 against resolution
0.093), but the pooled recalibration fit gives intercept **−0.28** and slope
**0.80** (ideal 0 and 1): forecasts are somewhat too extreme and too high in
the middle range. The slope depends on the training window: 0.84 and 0.64
when fitted on one or two years (2012, 2013 tests), 1.06 when fitted on three
(2014). Recalibration is not applied; it would need its own held-out year.

![Calibration](figures/validation/10_calibration.png)

### Threshold and decision analysis

- If probabilities were calibrated, the cost-optimal threshold at 3:1 would
  be 1/(1+3) = 0.25. The validation-tuned thresholds were 0.30–0.32. Using
  0.25 in every fold gives a pooled cost of 0.357 against 0.363 with the
  tuned thresholds, so tuning on one prior year gained nothing here.
- Against the best threshold chosen in hindsight on each test year, the tuned
  threshold costs 0.022–0.037 per day more (regret). That gap is the price of
  choosing a threshold without seeing the test year.
- The decision curve (net benefit per day) puts the same-day model above
  persistence, the PM-only model, "alert every day" and "never alert" at
  every threshold probability from 0.05 to 0.80; the margin is negligible
  near 0.05 (0.487 vs 0.486). At 0.25 it is 0.393 against 0.349 for
  persistence.
- Re-tuning the threshold for each cost ratio, the same-day model has the
  lowest pooled cost among deployable rules at 1:1, 2:1, 3:1, 5:1 and 10:1
  (`outputs/15_pooled_cost_sensitivity.csv`).

![Decision curve](figures/validation/11_decision_curve.png)

### Where the model helps and where it does not

- **Season.** Brier is 0.129 in winter against 0.232 for persistence, the
  largest gain. In summer the gain over the PM-only model is small (0.188 vs
  0.195), and at 3:1 the summer cost is higher than the PM-only model's
  (0.462 vs 0.447).
- **Regime-change days.** On the 355 days where tomorrow's alert state
  differs from today's, Brier falls from 0.457 (persistence) to 0.257. On the
  682 days with no change, the model is slightly *worse* than persistence
  (0.114 vs 0.106). The model earns its value at transitions and pays a small
  price on stable days.
- The dataset has one monitoring station, so station-level errors cannot be
  analysed.

![Error by group](figures/validation/12_error_by_group.png)

### Feature ablation

Each feature group was dropped and the model refitted in every fold.
Removing PM2.5 history raises Brier by 0.055 [0.045, 0.067]. Removing wind
raises cost by 0.034 [0.010, 0.065] per day, while its Brier interval just
includes zero ([−0.0002, 0.014]). Removing dew point, pressure, temperature or
season changes neither Brier nor cost detectably; all intervals include zero.
A smaller model may do as well, but choosing it from these results would use
the test years for selection, so it would need a new test period.
Weather alone (no PM history, Brier 0.218) is about as informative as PM
level alone (0.212); together they reach 0.163.

![Feature ablation](figures/validation/13_feature_ablation.png)

## What this analysis does not claim

These are associations in observational data from a single monitoring station.
Wind clearing pollution is physically plausible, but the dataset cannot separate
transport from local emission, and `cbwd` is a source-defined combined category
rather than a measured bearing. `Ir` and `Is` count **cumulated hours** of rain
and snow, not millimetres, so they are not precipitation intensity. The 75 and
250 µg/m³ lines are *daily* standards drawn on hourly data for orientation only.
Serial dependence, seasonality, station coverage and unmeasured emissions
prevent these marginal correlations from identifying an intervention effect.
The alert validation covers three test years from one station, 2012–2014. Its
intervals describe day-to-day sampling variation within those years, not
changes in later years. The 3:1 cost ratio is assumed, and the threshold
analysis inherits that assumption.

## Decision relevance

For an operations team planning outdoor shifts, the 2014 test supports
piloting the day-*d* alert model in place of a persistence rule: it cut alert
cost per day by 0.126 (95% CI 0.066–0.195) at the assumed cost ratio.
Rolling-origin validation over 2012–2014 gives a pooled reduction of 0.125
(95% CI 0.083–0.165) and the same ranking in every year.
It does not justify production restrictions or emissions interventions.
Before deployment, confirm the cost ratio with the team that bears it, re-test
on later years and other stations, and add a real weather-forecast feed, whose
potential value the upper-bound row estimates. Daily regulatory compliance
requires the applicable completeness rules for official reporting.

## Reproduce

```bash
python -m pip install -c ../../constraints.txt -r requirements.txt
python src/analyze.py
python src/alert_model.py
python -m unittest discover -s tests -v
```

`analyze.py` writes figures 01–07, the tables in `outputs/`, and
`outputs/findings.json`. `alert_model.py` writes figure 08,
`outputs/07_alert_metrics.csv`, one prediction per test day in
`outputs/08_alert_test_predictions.csv`, and `outputs/alert_findings.json`,
then runs `alert_validation.py`, which writes figures 09–13 to
`figures/validation/`, tables `outputs/09`–`16` (including one rolling-origin
prediction per test day) and `outputs/alert_validation.json`
(about 15 s in total on a laptop).
The tests check that every target is the next calendar day, that no
same-day feature uses day *d*+1, and that the daily-mean validity rule holds.
The validation tests check that folds are strictly ordered in time, that the
2014 fold reproduces the headline numbers, that flipping test-year targets
leaves every forecast unchanged, and the metric code (Brier decomposition,
calibration fit, net benefit, hindsight threshold, block bootstrap) on cases
with known answers.
The report's figures can be checked against those outputs; this README is
maintained separately and is not generated automatically.
The script asserts the input is a gap-free hourly index before
measuring gap lengths, because gap statistics on an irregular index would be
meaningless.

## Contents

- `src/analyze.py` — associations and the missing-data audit, documented
- `src/alert_model.py` — the next-day alert test, documented
- `src/alert_validation.py` — rolling-origin, calibration, decision,
  error-group and ablation stress tests, documented
- `tests/` — temporal-integrity and metric checks (16 tests)
- `figures/` — eight figures, plus five in `figures/validation/`, 200 dpi
- `outputs/` — gap audit, correlations, wind deciles, temperature bins,
  month × hour means, alert metrics and test predictions, validation tables
  09–16, plus `findings.json`, `alert_findings.json` and
  `alert_validation.json`
- `data/` — the source CSV, unmodified
- `source_materials/` — the original coursework script and the assignment brief

## Provenance

Data: [Beijing PM2.5 Dataset](https://archive.ics.uci.edu/dataset/381/beijing+pm2+5+data)
(Liang et al., 2015), UCI Machine Learning Repository — US Embassy Beijing PM2.5
readings paired with Beijing Capital International Airport meteorology,
2010-01-01 to 2014-12-31, used unmodified.

Developed from a course Seaborn assignment; the original script is kept in
`source_materials/` for comparison. AI tools were used for coding support and English editing; the author reviewed and verified all code, results and conclusions. Opposite Pearson/Spearman signs alone do not establish
non-monotonicity; binned summaries are descriptive and subject to confounding.

<style>.jp-RenderedMarkdown table{display:block;max-width:100%;overflow-x:auto}.jp-RenderedMarkdown td,.jp-RenderedMarkdown th{white-space:nowrap}.jp-RenderedMarkdown em{color:#5b6b70}.jp-RenderedMarkdown img{display:block;margin:18px auto 4px;border:1px solid #d2ddd9;border-radius:8px}main pre,main code{overflow-wrap:anywhere}</style>

# Equity Time-Series Forecasting
## ARMA / ARIMA Diagnostics and Benchmark Evaluation

**Coursework-based quantitative portfolio · Python / statsmodels · Reproducible analysis**

### Research question and main finding

Can parsimonious linear time-series models improve on simple forecasts of the supplied
Kweichow Moutai price series? This study distinguishes a model's fit, its residual adequacy,
and its performance on an untouched forecast window.

Within a pre-specified candidate set, training-only BIC selects **MA(2)**
(BIC **12274.6038**). Its fixed-origin 20-observation return RMSE is
**2.218777 percentage points**, versus **2.225323**
for a zero-return forecast: an RMSE improvement of **0.294%** on this window.
This is a descriptive comparison, not evidence of statistically significant or tradable outperformance.

**Robustness update.** Over 1,461 rolling one-step origins (2016–2021) the
MA(2) advantage shrinks to 0.023% of RMSE. Its block-bootstrap interval includes 1
(Diebold–Mariano *p* = 0.89), and a prevailing-mean forecast does better.
Volatility-scaled intervals with an empirical quantile are the only tested intervals
that reach nominal 95% coverage.

### Data and audit trail

`GZMTp.csv` is the unmodified course-supplied dataset: **2,911 prices**
from **2010-01-04** through **2021-12-31**. The original notebook identifies the
series as Kweichow Moutai. An independently verified vendor, adjustment policy,
and complete dividend treatment were not supplied. Accordingly, the study describes
the supplied closing-price series, not a total-return investment.

The date field is `Time`; `close` is the supplied positive closing price. Dates are
sorted and checked for uniqueness, missing values and finite positive prices before
log transformation. No synthetic weekends or holidays are inserted.
The transformation is z = 100 ln(P); returns are first differences of z.
A return value of 1 means a 1% log return; forecast errors are measured in percentage points.

There are **2,890 training returns**, ending **2021-12-03**.
The final **20 observations**, starting **2021-12-06**, form
one fixed-origin holdout. The first test return correctly uses the last training
price as its lagged price. No random split or observed-test-value updating is used.

### Methods

1. Diagnose stationarity on the complete training interval with constant-only ADF
   regressions and AIC lag selection; inspect return ACF/PACF.
2. Estimate AR(2), MA(2) and ARMA(2,1) on exactly the same training returns.
   Report parameters, AIC, BIC and convergence. BIC is specified before test evaluation.
3. Refit the BIC-selected model independently. Inspect residual time plots and ACF,
   and use Ljung–Box at lags 10 and 20 with model_df = p + q.
4. Forecast the final 20 returns in one call, with fixed parameters. Compare the
   model with zero-return and training-mean baselines on aligned dates.
5. Fit ARIMA(1,1,1) to undifferenced z with and without drift. Compare with a
   last-value baseline on the same z scale, then transform forecasts to prices.
6. Synthesize the evidence, add ARCH diagnostics, and inspect selection on earlier
   60% and 80% training prefixes without exposing the final holdout to tuning.
7. Robustness (`robustness.py`): rolling-origin one-step evaluation with nested BIC
   selection, forecast tests, bootstrap intervals, sensitivity, error analysis and
   interval calibration, described below.

The primary research notebook presents the complete numerical analysis in English. Original teaching material is retained separately for provenance.

### Out-of-sample results

Return forecast errors, in percentage points:

| Model | MAE | RMSE |
|---|---:|---:|
| MA(2) | 1.713472 | 2.218777 |
| Zero return | 1.724269 | 2.225323 |
| Training mean | 1.715787 | 2.219527 |

Log-price forecast errors, on the 100 ln(P) scale:

| Model | MAE_z | RMSE_z |
|---|---:|---:|
| ARIMA(1,1,1), no drift | 5.395387 | 5.983584 |
| ARIMA(1,1,1), drift | 4.531076 | 5.147919 |
| Last value | 5.429544 | 6.021481 |

The return and log-price RMSE values answer different questions and cannot be compared
directly. Both trend specifications are reported; neither is selected by repeatedly
optimizing against the final 20 observations.

![Return forecasts](results/q4_return_forecast.png)

### Diagnostics and interpretation

For MA(2), residual Ljung–Box p-values are **0.163988** at lag 10
and **0.0275137** at lag 20. At the 5% level, the decisions are respectively
**do not reject** and **reject** for the joint zero-autocorrelation null.
Thus the BIC winner is a provisional comparison model, not a fully adequate final
specification: the lag-20 check detects remaining linear dependence.
The tests do not establish independence,
normality or constant variance. The supplementary 10-lag ARCH-LM p-value is
**4.03846e-09**; the test rejects its no-ARCH null. Its usual asymptotic
interpretation is a diagnostic, not a guarantee that a specific volatility model is correct.

The earlier-prefix BIC results are in `results/training_selection_stability.csv`.
These describe sensitivity to the estimation period. BIC values from different
sample sizes are not ranked against one another.

`const` in the stationary ARIMA parameterization is the long-run location of returns;
the complete conditional mean also depends on lagged centered returns and innovations.
An MA term represents lagged innovations, not an arithmetic rolling average of prices.
For integrated models, `trend="t"` creates drift after differencing, while `trend="n"`
omits deterministic drift.

Under a conditional Gaussian log-price model, exp(predicted z / 100) is a **price
median**, not a mean. The mean additionally uses exp(forecast variance / 20000).
Transforming the two prediction-interval endpoints preserves their ordering and
produces an asymmetric price interval. These plug-in intervals do not fully account
for parameter uncertainty.

![Price forecasts](results/q5_price_forecast.png)

### Robustness: 1,461 rolling forecast origins

The 20-observation holdout is one draw. `robustness.py` repeats the comparison as
one-step-ahead forecasts for **every return from 2016-01-04 to 2021-12-31
(1,461 days, including the original holdout dates)**. Each model is re-estimated
every 20 trading days on an expanding window that ends before the block's first
forecast. Between refits the frozen parameters are filtered forward, so the forecast
for day *t* uses returns up to *t*−1 only; a unit test confirms that changing later
data leaves earlier forecasts unchanged. Training-only BIC selection is nested inside
every refit. All 836 fits converged.

| One-step forecast | RMSE ratio vs zero | Block-bootstrap 95% CI | OOS R² vs zero | DM *p* | Clark–West *p* |
|---|---:|---:|---:|---:|---:|
| Prevailing (expanding) mean | 0.99840 | 0.9964 – 1.0000 | 0.32% | 0.085 | 0.008 |
| AR(1) | 0.99905 | 0.9969 – 1.0007 | 0.19% | 0.334 | 0.045 |
| AR(2) | 0.99972 | 0.9965 – 1.0027 | 0.06% | 0.861 | 0.117 |
| **MA(2)** | **0.99977** | **0.9964 – 1.0029** | **0.05%** | **0.888** | **0.120** |
| ARMA(2,1) | 1.00089 | 0.9959 – 1.0073 | −0.18% | 0.723 | 0.300 |
| BIC-selected (nested) | 0.99977 | 0.9963 – 1.0029 | 0.05% | 0.888 | 0.120 |
| Equal-weight combination | 0.99958 | 0.9963 – 1.0028 | 0.08% | 0.786 | 0.135 |

DM: Diebold–Mariano on squared error, Newey–West variance (7 lags), Harvey–Leybourne–Newbold
correction, two-sided. Clark–West: one-sided test for nested models against the zero forecast.
Bootstrap: moving blocks of 20 days, 2,000 resamples, fixed seed.

What this changes:

- **The MA(2) result does not survive.** Over 1,461 origins its RMSE is 0.023% below
  the zero forecast. The interval includes 1, and the DM *p* is 0.89. BIC chose MA(2)
  at all 73 refits, so nested selection gives the same forecasts.
- **The best forecast is the simplest non-zero one.** The prevailing mean has the lowest RMSE
  (out-of-sample R² 0.32%) and beats MA(2) by 0.27% of squared error. Its
  Clark–West *p* of 0.008 indicates a small positive drift. Its DM *p* (0.085) becomes
  0.60 after Holm adjustment across the seven models, so no model has a significant
  squared-error advantage after accounting for multiple comparisons.
- **Direction is not predictable.** MA(2) gets the sign right on 50.6% of days
  (Pesaran–Timmermann *p* = 0.63), below the 51.6% up-day share that an
  always-positive forecast gets.
- **The notebook's own window is inconclusive.** A block bootstrap of the original
  20-day comparison (blocks of 4, 5,000 resamples) gives an MA(2)/zero RMSE ratio of
  0.9971 with a 95% interval of 0.978 – 1.014.

![Cumulative squared-error gain](results/robustness/cumulative_sse_gain.png)

*A rising line means the model is accumulating lower squared error than the zero
forecast. The MA(2) curve (identical to BIC-selected) loses most of its gain in a few
days in early 2021.*

**Sensitivity.** These conclusions hold under each alternative design tested. Refitting MA(2) every 5 or 60
days gives RMSE ratios of 0.99967 and 0.99976. A rolling 750-day window gives
0.99976 (CI 0.9938 – 1.0048), and rolling BIC selection gives 1.00003. Bootstrap
blocks of 5, 20 and 50 days all give MA(2) intervals of about 0.9964 – 1.0029.

**Error analysis.** MA(2) beats the zero forecast in four of six calendar years and
loses in 2018 (ratio 1.0024) and 2021 (1.0035). Splitting days by the ex-ante EWMA
volatility forecast, its RMSE ratio is 0.9970 in the calmest third, 0.9997 in the
middle third and 1.0011 in the most volatile third. The model's small gains come from
quiet markets and are given back when volatility is high. The 15 largest moves (top 1%)
account for 14.2% of the zero forecast's squared error. On those days MA(2) loses 1.13
squared-error units against a total gain of 2.67 over the full period.

![RMSE ratio by year](results/robustness/rmse_ratio_by_year.png)

**Prediction-interval calibration.** The ARCH-LM rejection matters more for
uncertainty than for the mean forecast. Nominal 95% one-step intervals centred on
MA(2) were scored for coverage (Kupiec) and violation clustering (Christoffersen):

| Variance for the 95% interval | Coverage | Violations | Mean width | Kupiec *p* | Christoffersen *p* |
|---|---:|---:|---:|---:|---:|
| Constant (model σ²) | 93.84% | 90 | 7.83 | 0.049 | 0.003 |
| Rolling 60-day variance | 92.81% | 105 | 7.47 | 0.0003 | 0.191 |
| EWMA, λ = 0.94 | 93.36% | 97 | 7.44 | 0.006 | 0.795 |
| EWMA + empirical quantile (FHS) | 95.14% | 71 | 8.20 | 0.805 | 0.741 |

Constant-variance intervals cluster their misses: after a miss, the next day misses
with probability 14.4%, against 5% expected. EWMA removes the clustering and improves the
mean Gaussian log score from 2.101 to 2.076 (DM *p* = 0.11). The Gaussian
quantile is still too narrow for these fat-tailed returns. Replacing 1.96 with the
empirical 95% quantile of past standardised returns (filtered historical simulation)
passes both tests, at the cost of intervals about 5% wider than the constant ones.

![Interval calibration](results/robustness/interval_calibration.png)

### Limitations and defensible next steps
One stock and one short holdout do not establish generalization. Market regimes,
corporate actions, price adjustment conventions and volatility clustering can affect
inference. The Gaussian, linear, constant-parameter models do not encode trading costs,
execution, economic identification or investment utility. A small RMSE advantage is
not automatically meaningful, and no strategy return is reported.

The rolling-origin study above covers one stock, one-step horizons and squared
or absolute loss. Its design was chosen after the original holdout had been seen,
so it is a robustness check, not a pre-registered test. EWMA uses the conventional
λ = 0.94 rather than an estimated GARCH model, because no GARCH library is in the
pinned environment. Remaining extensions are multi-step rolling evaluation,
estimated GARCH or Student-*t* densities, several stocks, and verified adjusted prices
and dividends. They are proposed, not claimed as completed.

### Provenance and reproducibility

This analysis develops the author's econometrics coursework and retains its original datasets and course notebook in source_materials. AI tools were used for coding support and English editing; the author reviewed and verified all code, results and conclusions. The data were supplied with the course; upstream vendor and price-adjustment details were not independently established.

`Research_Analysis.ipynb` contains the executed analysis; `Research_Analysis.html` provides the same narrative, code, tables and figures for offline reading. `results/` contains regenerated numerical evidence; `results/robustness/` holds
the rolling-origin forecasts, tests and figures from `robustness.py`, summarised in
`robustness_summary.json` and checked by `tests/test_robustness.py`. The reproduction runner verifies source hashes and compares recomputed tables with the established reference results before exporting the HTML and manifest.

Methods: statsmodels documentation for
[ARIMA](https://www.statsmodels.org/stable/generated/statsmodels.tsa.arima.model.ARIMA.html),
[ADF](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.adfuller.html),
[Ljung–Box](https://www.statsmodels.org/stable/generated/statsmodels.stats.diagnostic.acorr_ljungbox.html),
and [ARCH-LM](https://www.statsmodels.org/stable/generated/statsmodels.stats.diagnostic.het_arch.html).

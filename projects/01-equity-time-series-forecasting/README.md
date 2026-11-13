# Equity Time-Series Forecasting

**ARMA/ARIMA selection, residual diagnostics, and honest benchmark evaluation**

`Python` · `statsmodels` · `fixed-origin holdout` · `1,461 rolling origins` · `DM / Clark–West / block bootstrap` · `interval calibration` · `fully re-executed on every run`

---

## Headline

On a 2,911-observation daily price series (2010-01-04 to 2021-12-31), training-only
BIC selects **MA(2)**. Against an untouched 20-observation holdout it beats a
zero-return forecast by **0.29% of RMSE** — and residual diagnostics reject
adequacy at lag 20.

The point of the project is that **both halves of that sentence matter**. A 0.29%
RMSE edge on one window with 20 points is not evidence of a usable model, and
reporting it as such is the most common failure in student forecasting work.

**The robustness study shows the edge is not reliable.** Re-estimated every 20 days and scored
one step ahead on all 1,461 trading days from 2016 to 2021, MA(2) is only 0.023%
better than zero on RMSE. Its block-bootstrap 95% interval is 0.9964–1.0029 and the
Diebold–Mariano *p* is 0.89. A plain prevailing-mean forecast does better (out-of-sample
R² 0.32%). On the volatility side, constant-variance 95% intervals cover 93.8% and
cluster their misses (Christoffersen *p* = 0.003). EWMA scaling with an empirical
quantile reaches 95.1% coverage and passes both coverage tests.

## Research question

Can a parsimonious linear time-series model improve on a trivial forecast of this
price series? The study deliberately keeps three questions apart that are often
collapsed into one:

1. how well the model *fits* (information criteria),
2. whether its residuals are *adequate* (Ljung-Box, ARCH-LM),
3. whether it *forecasts* better than a benchmark (holdout RMSE/MAE).

A model can win on (1) and still fail (2) and (3). Here it does.

## Design decisions that keep the result honest

| Decision | Why it matters |
| --- | --- |
| BIC selection is specified **before** the holdout is touched | Otherwise the "winner" is chosen by looking at the answer |
| One fixed-origin forecast of all 20 steps, parameters frozen | No refitting, no feeding realised values back in |
| First test return uses the **last training price** as its lag | A common off-by-one that silently leaks information |
| Benchmarks (zero return, training mean) fixed in advance | A model that cannot beat "no change" has not shown anything |
| Returns and log prices reported on separate scales | Their RMSEs answer different questions and are not comparable |
| Transform `exp(z/100)` labelled a price **median**, not a mean | The mean needs the variance correction `exp(σ²/20000)` |

## Results

Return forecast errors, in percentage points, same 20 held-out dates:

| Model | MAE | RMSE |
| --- | ---: | ---: |
| **MA(2)** | **1.713472** | **2.218777** |
| Zero return | 1.724269 | 2.225323 |
| Training mean | 1.715787 | 2.219527 |

Log-price forecast errors, on the `100·ln(P)` scale:

| Model | MAE_z | RMSE_z |
| --- | ---: | ---: |
| ARIMA(1,1,1) with drift | 4.531076 | 5.147919 |
| ARIMA(1,1,1) no drift | 5.395387 | 5.983584 |
| Last value | 5.429544 | 6.021481 |

Residual diagnostics for MA(2): Ljung-Box *p* = 0.1640 at lag 10 (do not reject)
but 0.0275 at lag 20 (**reject**). The 10-lag ARCH-LM *p* = 4.0e-09 rejects
no-ARCH. So the BIC winner is a provisional comparison model with detectable
remaining structure and clear volatility clustering — not a final specification.

![Return forecasts](results/q4_return_forecast.png)

![Price forecasts](results/q5_price_forecast.png)

## Robustness: does the verdict survive 1,461 origins?

`robustness.py` repeats the comparison as one-step-ahead forecasts on an expanding
window, refitted every 20 trading days, with training-only BIC selection nested in
every refit (836 fits, all converged). Each forecast for day *t* uses data up to
*t*−1 only, and a unit test checks this.

| One-step, 2016-01-04 to 2021-12-31 | RMSE ratio vs zero | Bootstrap 95% CI | OOS R² | DM *p* |
| --- | ---: | ---: | ---: | ---: |
| Prevailing mean | 0.99840 | 0.9964–1.0000 | 0.32% | 0.085 |
| AR(1) | 0.99905 | 0.9969–1.0007 | 0.19% | 0.334 |
| **MA(2)** (= BIC choice at all 73 refits) | **0.99977** | **0.9964–1.0029** | **0.05%** | **0.888** |
| ARMA(2,1) | 1.00089 | 0.9959–1.0073 | −0.18% | 0.723 |
| Equal-weight combination | 0.99958 | 0.9963–1.0028 | 0.08% | 0.786 |

- After Holm adjustment across seven models, no forecast beats zero at 5%. Clark–West
  (for nested models) detects only a small drift, with *p* = 0.008 for the prevailing mean.
- MA(2) direction accuracy is 50.6% (Pesaran–Timmermann *p* = 0.63).
- MA(2) gains in the calmest volatility tercile (RMSE ratio 0.9970) and loses in the
  most volatile (1.0011). By year it wins in 4 of 6 years.
- Results are stable to refit frequency (5/20/60 days), a rolling 750-day window and
  bootstrap block length (5/20/50).
- A block bootstrap of the original 20-day window gives a 95% interval of 0.978–1.014
  for the RMSE ratio.
- 95% interval coverage: constant variance 93.8%, EWMA 93.4%, EWMA + empirical
  quantile (FHS) 95.1%. Only FHS passes both Kupiec (*p* = 0.80) and Christoffersen (*p* = 0.74).

![Cumulative squared-error gain](results/robustness/cumulative_sse_gain.png)

## What I would do differently with more time

The robustness design was chosen after seeing the original holdout, so it is a check, not a
pre-registered test. Remaining steps are multi-step rolling evaluation, estimated
GARCH or Student-*t* predictive densities (the pinned environment has no GARCH
library, so EWMA uses the conventional λ = 0.94), more than one stock, and verified
vendor and dividend adjustments. These are next steps, not results I am claiming.

## Reproduce

Use **Windows x86-64 with AVX2/FMA support and CPython 3.12.10** for the original
strict numerical reference. The runner fixes OpenBLAS to the Haswell kernel,
uses one numerical thread, and disables NumPy AVX-512 dispatch before starting
the notebook kernel. Package versions alone did not prevent small fitting
differences between cloud processors; the profile is recorded in
`results/environment.json`. Linux
produced `MAE_z=4.5313198708117` for the drift model versus the original
`4.531076030729077`, outside `rtol=1e-6, atol=1e-8`; Linux reproduction is not
certified against that reference. The runner retains the same strict checks
on every platform. Run through `run_analysis.py` to apply the profile; opening
the notebook independently does not configure it. See
[the environment notes](../../REPRODUCING.md).

```bash
pip install -c ../../constraints.txt -r requirements.txt
python run_analysis.py
python -m unittest discover -s tests -v
```

`run_analysis.py` first runs `robustness.py`. It is single-threaded and took 3–4 minutes on an otherwise idle machine; a run on a heavily shared machine took about 4.6 hours, with identical numbers.
It writes `results/robustness/` and stops on any failure, then runs the notebook
verifier below. The robustness script recomputes the notebook's MA(2) holdout
forecast and stops if it differs from `reference_results.json`. The 13 tests in `tests/` check
for look-ahead leakage, test the statistics against closed forms and known cases, and
recompute the committed summary from the committed forecasts. The robustness outputs
are not part of the 252-value reference comparison. They are deterministic for a fixed
environment (seeded bootstrap) and covered by the manifest.

`run_analysis.py` is a verifier, not just a runner. It

1. checks the SHA-256 of every input file against `provenance.json`,
2. clears all notebook outputs and re-executes the notebook from scratch,
3. fails if any cell errors,
4. compares every regenerated number against `reference_results.json` at
   `rtol=1e-6`,
5. re-exports the HTML report and rewrites `MANIFEST_SHA256.json`.

Keep the repository's root `portfolio_common/` directory alongside `projects/`;
the project entry point locates it without requiring `PYTHONPATH`. It can be
called from the project directory or by script path from another directory.
Before execution, exact package versions are checked against the read-only
`requirements.txt`. Missing packages or mismatches stop the run with a clear
error; actual versions and mismatches are recorded in `results/environment.json`,
including failed checks. The root-level `environment.json` is a historical
record and is not overwritten. `python run_analysis.py --check-only` checks
environment, input hashes, English source and source synchronization without
executing the notebook or certifying regenerated numbers.

`Research_Analysis.ipynb` is the canonical analysis. From the repository root,
use `python -B portfolio_common/notebook_source.py projects/01-equity-time-series-forecasting`
to regenerate `analysis.py`, or add `--check` to verify synchronization.
For edits made to the exported Python cells, `--update-notebook-code` explicitly
imports them into the notebook and clears stale outputs; it never executes the
analysis. The runner rejects an unsynchronized export. Full-training candidate
models are fitted once and reused for comparison, diagnostics, forecasts and
the 100% stability check; the 60% and 80% prefixes still receive separate fits.

Last verified run: **11 reference tables, 252 numeric values matched, 0 errors**
(see `results/verification.json`).

## Contents

- `Research_Analysis.ipynb` / `.html` — the executed analysis
- `REPORT.md` / `FIRST_READ.html` — the written report
- `analysis.py` — the analysis as a plain module
- `results/` — regenerated tables and figures
- `robustness.py`, `results/robustness/` — rolling-origin evaluation, tests of
  forecast accuracy, sensitivity, error analysis and interval calibration
- `tests/` — unit and consistency tests for the robustness study
- `GZMTp.csv` — the input series (2,911 daily closes)
- `source_materials/` — the original course notebook and dataset, unmodified

## Provenance and limitations

Developed from supplied econometrics coursework; the original course notebook
and dataset are retained unmodified in `source_materials/` for comparison. The
data were provided with the course: the upstream vendor, adjustment policy and
dividend treatment were **not** independently verified, so the study describes
the supplied closing-price series rather than a total-return investment. AI tools were used for coding support and English editing; the author reviewed and verified all code, results and conclusions. Retained source materials support comparison.

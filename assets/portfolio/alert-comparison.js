(() => {
  // Pooled 2012–2014 out-of-sample costs from Project 05,
  // outputs/15_pooled_cost_sensitivity.csv. Each ratio uses thresholds
  // selected separately for that ratio on the preceding validation year.
  const costs = {
    1: [0.3423336547733848, 0.3442622950819672, 0.23529411764705882],
    2: [0.4956605593056895, 0.41947926711668276, 0.31436837029893927],
    3: [0.4879459980713597, 0.43490838958534234, 0.36258437801350046],
    5: [0.4879459980713597, 0.43876567020250723, 0.4127290260366442],
    10: [0.4879459980713597, 0.46383799421407906, 0.43683702989392476],
  };
  const chartMaximum = 0.5;
  const panel = document.querySelector(".decision-panel");
  const controls = panel.querySelector(".ratio-controls");
  const rows = [...panel.querySelectorAll(".policy-row")].map((row) => ({
    value: row.querySelector(".bar-value"),
    bar: row.querySelector(".bar-fill"),
  }));
  const reduction = panel.querySelector("[data-cost-reduction]");
  const ratioLabel = panel.querySelector("[data-current-ratio]");

  function render(ratio) {
    const scenario = costs[ratio];
    const [persistence, , model] = scenario;
    rows.forEach(({ value, bar }, index) => {
      const cost = scenario[index];
      value.textContent = cost.toFixed(3);
      bar.style.setProperty("--bar", `${100 * cost / chartMaximum}%`);
    });
    reduction.textContent = `${Math.round(100 * (persistence - model) / persistence)}%`;
    ratioLabel.textContent = `${ratio}:1`;
  }

  controls.addEventListener("change", (event) => render(event.target.value));
  window.addEventListener("pageshow", () => render(controls.querySelector("input:checked").value));
  controls.hidden = false;
})();

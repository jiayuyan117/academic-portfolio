(() => {
  const panel = document.querySelector(".scenario-panel");
  const chooser = panel.querySelector(".scenario-controls");
  const select = chooser.querySelector("select");
  const values = [...panel.querySelectorAll(".scenario-value")];
  const bars = [...panel.querySelectorAll(".scenario-bar")];
  const output = panel.querySelector(".scenario-output");
  const paths = new Map(
    [...panel.querySelectorAll("tr[data-ceiling]")].map((row) => [
      row.dataset.ceiling,
      [...row.querySelectorAll("td")].map((cell) => cell.textContent),
    ]),
  );

  function render() {
    const path = paths.get(select.value);
    path.forEach((share, index) => {
      values[index].textContent = share;
      bars[index].style.setProperty("--share", share);
    });
    output.value = path.at(-1);
  }

  select.addEventListener("change", render);
  window.addEventListener("pageshow", render);
  chooser.hidden = false;
  render();
})();

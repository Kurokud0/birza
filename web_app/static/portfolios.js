/* Список портфелей, редактор и задания расчёта. Общие функции — в app.js. */
const percentageFields = ["exposure", "max_weight", "commission", "slippage", "dividend_tax"];
function renderPortfolios() {
  const container = $("#portfolio-items");
  container.replaceChildren();
  $("#portfolios-panel").classList.toggle(
    "is-empty",
    bootstrap.portfolios.length === 0,
  );
  for (const item of bootstrap.portfolios) {
    const text = item.name || "Портфель";
    const button = action(
      text,
      () => selectPortfolio(item.portfolio_id),
      "portfolio-item" + (item.portfolio_id === selectedId ? " active" : ""),
    );
    button.append(node("small", new Date(item.created_at).toLocaleString("ru-RU", {
      day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
    })));
    container.append(button);
  }
  if (!container.childElementCount)
    container.append(node("p", "Портфели не найдены", "hint"));
}
async function selectPortfolio(id) {
  redrawChart = null;
  clearTimeout(pollTimer);
  const requestId = ++requestNumber;
  selectedId = id;
  chartRows = [];
  errorBox("#global-error");
  renderPortfolios();
  $("#detail").replaceChildren(node("p", "Загружаем портфель…", "muted"));
  const result = await api("/api/portfolios/" + id);
  if (requestId !== requestNumber) return;
  details = result;
  renderDetails();
}
function renderDetails() {
  const container = $("#detail");
  container.replaceChildren();
  const header = node("div", undefined, "detail-header");
  header.append(node("h2", details.portfolio.name));
  const actions = node("div", undefined, "portfolio-actions");
  actions.append(
    action("Настройки", () => openEditor(details)),
    action("Удалить", removePortfolio, "quiet"),
  );
  header.append(actions);
  container.append(header);
  const controls = node("div", undefined, "detail-controls");
  const select = node("select");
  select.setAttribute("aria-label", "Версия настроек");
  details.versions.forEach((version, i) => {
    const option = node(
      "option",
      `Версия ${details.versions.length - i} · ${dateText(version.created_at)}`,
    );
    option.value = version.version_id;
    select.append(option);
  });
  select.hidden = details.versions.length < 2;
  controls.append(select);
  const start = action(
    "Рассчитать",
    async () => {
      start.disabled = true;
      try {
        clearTimeout(pollTimer);
        requestNumber++;
        chartRows = [];
        container.querySelector(".result-area").replaceChildren();
        const job = await api("/api/versions/" + select.value + "/jobs", {
          snapshot_id: bootstrap.source.snapshot_id,
        });
        await watchJob(job.job_id);
      } finally {
        start.disabled = false;
      }
    },
    "primary",
  );
  controls.append(start);
  container.append(controls);
  container.append(
    node("div", undefined, "job-area"),
    node("div", undefined, "result-area"),
  );
  const update = () => {
    clearTimeout(pollTimer);
    requestNumber++;
    chartRows = [];
    container.querySelector(".result-area").replaceChildren();
    start.disabled = !bootstrap.source;
    const job = details.jobs.find((item) => item.version_id === select.value);
    if (job)
      watchJob(job.job_id).catch((error) =>
        errorBox("#global-error", error.message),
      );
    else
      container
        .querySelector(".job-area")
        .replaceChildren(
          node("p", "Настройки сохранены. Запустите первый расчёт.", "hint"),
        );
  };
  select.addEventListener("change", update);
  update();
}

async function removePortfolio() {
  if (
    !window.confirm(
      "Удалить выбранную конфигурацию вместе с её расчётами?",
    )
  )
    return;
  await api("/api/portfolios/" + selectedId + "/delete", {});
  clearTimeout(pollTimer);
  requestNumber++;
  selectedId = null;
  details = null;
  chartRows = [];
  await loadBootstrap();
  if (bootstrap.portfolios.length)
    await selectPortfolio(bootstrap.portfolios[0].portfolio_id);
  else renderEmpty();
}

function renderEmpty() {
  const empty = node("div", undefined, "empty");
  const create = action("Создать портфель", () => openEditor(), "primary");
  create.id = "empty-create";
  create.disabled = !bootstrap.source;
  empty.append(
    node("h2", "Портфелей пока нет"),
    node("p", "Выберите компании и настройте стратегию."),
    create,
  );
  $("#detail").replaceChildren(empty);
}
function logsText(logs) {
  return logs
    .map(
      (item) =>
        `${new Date(item.created_at).toLocaleTimeString("ru-RU")}  ${item.message}`,
    )
    .join("\n");
}
async function watchJob(id) {
  const requestId = requestNumber;
  const result = await api("/api/jobs/" + id);
  if (requestId !== requestNumber || !$("#detail .job-area")) return;
  const job = result.job;
  const area = $("#detail .job-area");
  area.replaceChildren();
  const box = node("div", undefined, "status-box");
  box.append(badge(job.status));
  if (["queued", "running"].includes(job.status)) {
    box.append(node("p", `Выполнено ${Math.round(job.progress * 100)}%`));
    const progress = node("progress");
    progress.max = 1;
    progress.value = job.progress;
    progress.setAttribute("aria-label", "Прогресс расчёта");
    box.append(progress);
    if (job.status === "queued")
      box.append(
        action("Отменить задание", async () => {
          await api("/api/jobs/" + id + "/cancel", {});
          await watchJob(id);
        }),
      );
    clearTimeout(pollTimer);
    pollTimer = setTimeout(
      () =>
        watchJob(id).catch((error) => errorBox("#global-error", error.message)),
      1500,
    );
  } else box.classList.add("finished");
  if (job.error) box.append(node("p", job.error, "error"));
  const log = node("details");
  log.append(
    node("summary", "Журнал"),
    node("pre", logsText(result.logs) || "Записей пока нет", "log"),
  );
  if (job.status === "succeeded") {
    await showResult(job.run_id, requestId);
    const calculation = $("#calculation-details");
    if (requestId !== requestNumber || !calculation) return;
    calculation.append(node("h4", "Журнал"), log.querySelector("pre"));
  } else {
    box.append(log);
    area.append(box);
  }
}
function updateSelection() {
  const checked = form.querySelectorAll("[name=ticker]:checked").length;
  $("#selection-count").textContent = `· выбрано ${checked}`;
}
function renderTickers(selected) {
  const container = $("#ticker-list");
  container.replaceChildren();
  for (const item of bootstrap.source.instruments) {
    const label = node("label");
    label.title = `${item.name} · История ${dateText(item.history_start)} — ${dateText(item.history_end)}`;
    const input = node("input");
    input.type = "checkbox";
    input.name = "ticker";
    input.value = item.ticker;
    input.checked = selected.includes(item.ticker);
    input.addEventListener("change", updateSelection);
    const text = node("span");
    text.append(
      node("b", item.ticker),
      document.createTextNode(" " + item.name),
    );
    label.append(input, text);
    container.append(label);
  }
  $("#ticker-search").value = "";
  updateSelection();
}
function sourceFields() {
  const source = bootstrap.source;
  const first = new Date(source.start);
  first.setUTCDate(first.getUTCDate() + 1);
  form.elements.start.min = first.toISOString().slice(0, 10);
  form.elements.start.max = source.end;
  form.elements.end.min = form.elements.start.min;
  form.elements.end.max = source.end;
}
function fillPortfolioFields(config) {
  for (const [key, value] of Object.entries(config)) {
    const input = form.elements[key];
    if (input && value != null) input.value = percentageFields.includes(key) ? value * 100 : value;
  }
}
function openEditor(existing) {
  editingId = existing?.portfolio.portfolio_id;
  pendingVersion = null;
  form.reset();
  errorBox("#form-error");
  $("#editor-title").textContent = existing
    ? "Новая версия настроек"
    : "Новый портфель";
  form.elements.name.readOnly = Boolean(existing);
  form.elements.name.value = existing?.portfolio.name || "";
  const select = form.elements.snapshot_id;
  select.replaceChildren();
  for (const item of bootstrap.snapshots) {
    const option = node(
      "option",
      `Снимок от ${dateText(item.created_at)} · ${item.snapshot_id.slice(0, 8)}`,
    );
    option.value = item.snapshot_id;
    select.append(option);
  }
  select.value = bootstrap.source.snapshot_id;
  sourceFields();
  const config = existing?.versions[0].config;
  const preset = form.elements.preset;
  preset.replaceChildren();
  for (const [key, share] of Object.entries(bootstrap.presets)) {
    const option = node("option", `${presetNames[key] || key} · ${percent(share)} акций`);
    option.value = key;
    preset.append(option);
  }
  const custom = node("option", "Свой профиль"); custom.value = "custom"; preset.append(custom);
  fillPortfolioFields(bootstrap.defaults);
  // Скрытые исследовательские параметры сохраняем при редактировании старой версии.
  calculationOptions = {
    lookback: config?.lookback ?? bootstrap.defaults.lookback,
    return_mode: config?.return_mode ?? bootstrap.defaults.return_mode,
  };
  const rebalance = form.elements.rebalance_sessions;
  rebalance.querySelector("[data-custom]")?.remove();
  const interval = config?.rebalance_sessions ?? bootstrap.defaults.rebalance_sessions;
  if (!Array.from(rebalance.options).some(option => Number(option.value) === interval)) {
    const option = node("option", `Раз в ${interval} сессий`);
    option.value = interval;
    option.dataset.custom = "true";
    rebalance.append(option);
  }
  rebalance.value = interval;
  $("#strategy-settings").open = false;
  if (config) {
    fillPortfolioFields(config);
  } else {
    form.elements.start.value =
      bootstrap.source.end >= "2024-01-03" &&
      bootstrap.source.start < "2024-01-03"
        ? "2024-01-03"
        : form.elements.start.min;
    form.elements.end.value = bootstrap.source.end;
  }
  renderTickers(
    config?.tickers || bootstrap.source.instruments.map((item) => item.ticker),
  );
  setAllocation((config?.exposure ?? bootstrap.presets[bootstrap.defaults.preset]) * 100);
  $("#editor").showModal();
}
async function submitPortfolio(event) {
  event.preventDefault();
  errorBox("#form-error");
  const button = $("#submit-portfolio");
  button.disabled = true;
  try {
    const total =
      Number(form.elements.exposure.value) +
      Number(form.elements.bond_share.value);
    if (Math.abs(total - 100) > 0.00001)
      throw new Error("Доли акций и защитной части должны давать 100%");
    if (!pendingVersion) {
      const config = {...calculationOptions};
      for (const key of ["start", "end", "preset", "method"])
        config[key] = form.elements[key].value;
      for (const key of ["capital", "rebalance_sessions"])
        config[key] = Number(form.elements[key].value);
      for (const key of percentageFields)
        config[key] = Number(form.elements[key].value) / 100;
      config.tickers = Array.from(
        form.querySelectorAll("[name=ticker]:checked"),
        (input) => input.value,
      );
      const body = { config, snapshot_id: form.elements.snapshot_id.value };
      const result = editingId
        ? await api("/api/portfolios/" + editingId + "/versions", body)
        : await api("/api/portfolios", {
            ...body,
            name: form.elements.name.value.trim(),
          });
      pendingVersion = result.version_id;
      editingId = result.portfolio_id || editingId;
    }
    await api("/api/versions/" + pendingVersion + "/jobs", {
      snapshot_id: form.elements.snapshot_id.value,
    });
    await loadBootstrap(form.elements.snapshot_id.value);
    await selectPortfolio(editingId);
    $("#nav-portfolios").click();
    $("#editor").close();
  } catch (error) {
    errorBox(
      "#form-error",
      (pendingVersion ? "Настройки уже сохранены. Повторите запуск: " : "") +
        error.message,
    );
  } finally {
    button.disabled = false;
  }
}

$("#editor").addEventListener("close", () => {
  if (pendingDataSnapshot) {
    const id = pendingDataSnapshot;
    pendingDataSnapshot = null;
    loadBootstrap(id).catch((error) =>
      errorBox("#global-error", error.message),
    );
  }
});
$("#create").addEventListener("click", () => openEditor());
$("#close-editor").addEventListener("click", () => $("#editor").close());
$("#cancel-editor").addEventListener("click", () => $("#editor").close());
form.addEventListener("submit", submitPortfolio);
function setAllocation(equity, custom = false) {
  if (!Number.isFinite(equity) || equity < 0 || equity > 100) return;
  equity = Number(equity.toFixed(4));
  form.elements.exposure.value = equity;
  form.elements.bond_share.value = Number((100 - equity).toFixed(4));
  $("#allocation-slider").value = equity;
  if (custom) form.elements.preset.value = "custom";
  pendingVersion = null;
}
form.elements.preset.addEventListener("change", () => {
  const shares = bootstrap.presets;
  if (form.elements.preset.value !== "custom")
    setAllocation(shares[form.elements.preset.value] * 100);
});
form.elements.exposure.addEventListener("input", (event) =>
  setAllocation(event.target.valueAsNumber, true),
);
form.elements.bond_share.addEventListener("input", (event) =>
  setAllocation(100 - event.target.valueAsNumber, true),
);
$("#allocation-slider").addEventListener("input", (event) =>
  setAllocation(event.target.valueAsNumber, true),
);
form.addEventListener("input", () => {
  pendingVersion = null;
});
form.elements.snapshot_id.addEventListener("change", async () => {
  try {
    await loadBootstrap(form.elements.snapshot_id.value);
    sourceFields();
    renderTickers(bootstrap.source.instruments.map((item) => item.ticker));
  } catch (error) {
    errorBox("#form-error", error.message);
  }
});
$("#ticker-search").addEventListener("input", (event) => {
  const search = event.target.value.toLocaleLowerCase();
  for (const label of $("#ticker-list").children)
    label.hidden = !label.textContent.toLocaleLowerCase().includes(search);
});
for (const [selector, checked] of [
  ["#select-all", true],
  ["#select-none", false],
])
  $(selector).addEventListener("click", () => {
    for (const input of form.querySelectorAll("[name=ticker]"))
      input.checked = checked;
    pendingVersion = null;
    updateSelection();
  });

/* Показ готовых результатов и прогноза. Рисование графика — chart.js. */
async function allRows(runId, dataset) {
  const rows = [];
  while (true) {
    const page = await api(
      `/api/runs/${runId}?dataset=${dataset}&offset=${rows.length}`,
    );
    rows.push(...page.rows);
    if (page.rows.length < 1000) return { rows, config: page.config };
  }
}
async function showResult(runId, requestId) {
  const [metricsResult, history] = await Promise.all([
    api("/api/runs/" + runId),
    allRows(runId, "daily"),
  ]);
  if (requestId !== requestNumber) return;
  const area = $("#detail .result-area");
  area.replaceChildren();
  const metrics = metricsResult.rows[0],
    config = history.config;
  if (!metrics || !history.rows.length)
    throw new Error("У расчёта нет сохранённых результатов");
  const offset = Math.max(0, (metrics.sessions - 1) * config.tickers.length);
  const weights = await api(
    `/api/runs/${runId}?dataset=weights&offset=${offset}`,
  );
  if (requestId !== requestNumber) return;
  chartRows = history.rows;
  chartCapital = config.capital;
  const cards = node("div", undefined, "metrics");
  for (const [label, value, explanation] of [
    [
      "Стоимость портфеля",
      money(chartRows.at(-1).nav),
      "Акции, деньги и дивиденды к получению",
    ],
    [
      "Доходность за период",
      percent(metrics.total_return),
      "Изменение стоимости относительно начального капитала после издержек",
    ],
    [
      "Максимальная просадка",
      percent(metrics.max_drawdown),
      "Наибольшее снижение от предыдущего максимума, включая начальный капитал",
    ],
    [
      "Среднегодовая · CAGR",
      percent(metrics.cagr),
      "Геометрическая доходность в годовом выражении. Для периода короче года — экстраполяция",
    ],
    [
      "Годовая волатильность",
      percent(metrics.volatility),
      "Стандартное отклонение доходностей, приведённое к году по частоте сессий периода",
    ],
    [
      "Коэффициент Шарпа",
      metrics.sharpe_excess_cash == null
        ? "—"
        : metrics.sharpe_excess_cash.toLocaleString("ru-RU", {
            maximumFractionDigits: 2,
          }),
      "Доходность сверх модельной денежной ставки, делённая на её волатильность; в годовом выражении",
    ],
  ]) {
    const card = node("div", undefined, "metric");
    card.append(node("div", label, "label"), node("strong", value));
    card.title = explanation;
    card.setAttribute("aria-description", explanation);
    cards.append(card);
  }
  area.append(cards);
  const heading = node("div", undefined, "chart-heading");
  const controls = node("div", undefined, "chart-controls");
  const period = node("select");
  period.id = "chart-period";
  period.setAttribute("aria-label", "Период графика");
  for (const [value, text] of [[90, "3 месяца"], [365, "1 год"], [0, "Весь период"]]) {
    const option = node("option", text);
    option.value = value;
    period.append(option);
  }
  const mode = node("select");
  mode.id = "chart-mode";
  mode.setAttribute("aria-label", "Показатель графика");
  for (const [value, text] of [["nav", "Стоимость"], ["drawdown", "Просадка"]]) {
    const option = node("option", text);
    option.value = value;
    mode.append(option);
  }
  controls.append(period, mode);
  heading.append(controls);
  area.append(heading);
  const chart = node("div", undefined, "chart");
  chart.id = "history-chart";
  area.append(chart);
  let forecast;
  redrawChart = () => {
    if (chart.isConnected) drawHistory(chart, chartRows, chartCapital, mode.value, {
      forecast, periodDays: Number(period.value),
    });
  };
  mode.addEventListener("change", redrawChart);
  period.addEventListener("change", redrawChart);
  redrawChart();
  renderForecast(area, runId, chartRows.at(-1).date.slice(0, 10), result => {
    forecast = result;
    redrawChart();
  });
  const download = node("a", "Скачать CSV");
  download.href = "/api/runs/" + runId + "/history.csv";
  renderComposition(area, weights.rows, chartRows.at(-1));
  const calculation = node("details");
  calculation.id = "calculation-details";
  calculation.append(node("summary", "Детали расчёта"));
  renderStatistics(calculation, metrics, config, chartRows);
  renderSettings(calculation, config);
  calculation.append(download);
  area.append(calculation);
}

function renderForecast(area, runId, anchor, onResult) {
  const section = node("section", undefined, "forecast-panel");
  const message = node("p", "Загружаем прогноз…", "hint");
  message.setAttribute("role", "status");
  const retry = node("button", "Повторить");
  retry.hidden = true;
  section.append(message, retry);
  area.append(section);
  if (bootstrap.source?.end && anchor < bootstrap.source.end) {
    message.textContent = "Для прогноза обновите расчёт портфеля.";
    return;
  }
  function render(result) {
    section.replaceChildren();
    onResult(result);
    const final = result.points.at(-1);
    const summary = node("p", undefined, "forecast-summary");
    summary.append(node("span", "Прогноз · 21 сессия", "muted"), node("strong", money(final.central)), node("span", percent(result.central_return), "muted"));
    section.append(summary);
    if (result.unmodeled_weight > 0) {
      const excluded = result.assets.filter(asset => asset.unavailable_reason && asset.weight > 0).map(asset => asset.ticker).join(", ");
      section.append(node("p", `${excluded} · ${percent(result.unmodeled_weight)} без прогноза, стоимость зафиксирована.`, "hint"));
    }
    section.append(node("p", "Пунктир — прогноз. Серая область — диапазон по прошлым ошибкам, без гарантии попадания.", "hint"));
    for (const asset of result.assets) {
      const row = area.querySelector(`[data-ticker="${asset.ticker}"]`);
      if (!row) continue;
      const expected = row.querySelector(".asset-forecast");
      expected.textContent = percent(asset.expected_total_return_21);
      expected.title = asset.unavailable_reason || (asset.seen_in_training ? "" : "Компания отсутствовала в обучающей выборке");
      row.querySelector(".asset-risk").textContent = percent(asset.volatility_annual);
    }
  }
  async function calculate() {
    retry.hidden = true;
    message.textContent = "Загружаем прогноз…";
    try {
      let job = await api("/api/runs/" + runId + "/forecast", {});
      while (section.isConnected && ["queued", "running"].includes(job.status)) {
        message.textContent = `Рассчитываем прогноз… ${Math.round(job.progress * 100)}%`;
        await new Promise(resolve => setTimeout(resolve, 1200));
        if (!section.isConnected) return;
        job = await api("/api/forecasts/" + job.forecast_id);
      }
      if (!section.isConnected) return;
      if (job.status !== "succeeded") throw new Error(job.message);
      render(job.result);
    } catch (error) {
      if (section.isConnected) {
        message.textContent = error.message;
        retry.hidden = false;
      }
    }
  }
  retry.addEventListener("click", calculate);
  calculate();
}

function resultTable(title, entries, id) {
  const section = node("section");
  section.id = id;
  section.append(node("h4", title));
  const table = node("table"),
    body = node("tbody");
  for (const [label, value] of entries) {
    const row = node("tr"),
      heading = node("th", label);
    heading.scope = "row";
    row.append(heading, node("td", value, "number"));
    body.append(row);
  }
  table.append(body);
  section.append(table);
  return section;
}

function renderStatistics(area, metrics, config, rows) {
  // Старые сохранённые расчёты дополняем по их дневной истории, без перезаписи БД.
  const sum = (key) => rows.reduce((total, row) => total + (row[key] || 0), 0);
  const returns = rows.map((row) => row.net_return);
  const section = resultTable(
    "Подробнее о результате",
    [
      [
        "Прибыль за период",
        money(metrics.profit ?? rows.at(-1).nav - config.capital),
      ],
      [
        "Лучшая сессия",
        percent(metrics.best_session_return ?? Math.max(...returns)),
      ],
      [
        "Худшая сессия",
        percent(metrics.worst_session_return ?? Math.min(...returns)),
      ],
      [
        "Положительных сессий",
        percent(
          metrics.positive_sessions_fraction ??
            returns.filter((value) => value > 0).length / rows.length,
        ),
      ],
      [
        "Начислено дивидендов",
        money(metrics.dividend_income ?? sum("dividend_income")),
      ],
      [
        "Процентный доход защитной части",
        money(metrics.cash_income ?? sum("cash_income")),
      ],
      ["Комиссия и проскальзывание", money(metrics.cost)],
      ["Торговых сессий", String(metrics.sessions)],
    ],
    "result-statistics",
  );
  area.append(section);
}

function renderSettings(area, config) {
  const methods = {
    equal_weight: "Равные веса",
    min_variance: "Минимальная дисперсия",
    rf_only: "Только защитная часть",
  };
  const entries = [
    ["Период", `${dateText(config.start)} — ${dateText(config.end)}`],
    ["Профиль", presetNames[config.preset]],
    ["Начальный капитал", money(config.capital)],
    [
      "Акции / защитная часть",
      `${percent(config.exposure)} / ${percent(1 - config.exposure)}`,
    ],
    ["Распределение акций", methods[config.method]],
    ["Лимит одной акции, от всего портфеля", percent(config.max_weight)],
    ["Ребалансировка", `Каждые ${config.rebalance_sessions} сессий`],
    ["Комиссия", percent(config.commission)],
    ["Проскальзывание", percent(config.slippage ?? bootstrap.defaults.slippage)],
    ["Налог на дивиденды", percent(config.dividend_tax ?? bootstrap.defaults.dividend_tax)],
    [
      "Дивиденды",
      config.return_mode === "total_return"
        ? "Учтены"
        : "Не учитываются",
    ],
  ];
  if (config.method === "min_variance")
    entries.push(["Окно оценки риска", `${config.lookback} сессий`]);
  const section = resultTable("Настройки расчёта", entries, "result-settings");
  area.append(section);
}

function renderComposition(area, weights, lastDay) {
  const section = node("details");
  section.id = "composition";
  section.append(node("summary", "Состав и прогноз"));
  const scroll = node("div", undefined, "table-scroll");
  const table = node("table"),
    head = node("thead"),
    header = node("tr");
  header.append(
    node("th", "Актив"),
    node("th", "Доля капитала", "number"),
    node("th", "Стоимость, ₽", "number"),
    node("th", "Прогноз · 21 сессия", "number"),
    node("th", "Риск · год", "number"),
  );
  head.append(header);
  table.append(head);
  const body = node("tbody");
  const rows = weights.map((item) => ({
    name: item.ticker,
    weight: item.weight,
    value: item.weight * lastDay.nav,
  }));
  rows.sort((a, b) => b.weight - a.weight);
  rows.push({
    name: "Денежные средства",
    weight: lastDay.cash / lastDay.nav,
    value: lastDay.cash,
  });
  rows.push({
    name: "Дивиденды к получению",
    weight: lastDay.dividend_receivable / lastDay.nav,
    value: lastDay.dividend_receivable,
  });
  for (const item of rows) {
    const row = node("tr");
    row.dataset.ticker = item.name;
    row.append(
      node("td", item.name),
      node("td", percent(item.weight), "number"),
      node(
        "td",
        Number(item.value).toLocaleString("ru-RU", {
          maximumFractionDigits: 0,
        }),
        "number",
      ),
    );
    row.append(node("td", "—", "number asset-forecast"), node("td", "—", "number asset-risk"));
    body.append(row);
  }
  table.append(body);
  scroll.append(table);
  section.append(scroll);
  area.append(section);
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (redrawChart && !$("#portfolios-panel").hidden) redrawChart();
  }, 120);
});

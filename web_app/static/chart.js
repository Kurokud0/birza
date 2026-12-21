/* История и прогноз на одной временной шкале, без выдуманных дневных точек. */
function drawHistory(container, rows, capital, mode, options = {}) {
  const hadFocus = container.contains(document.activeElement);
  container.replaceChildren();
  if (!rows.length) return;
  const ns = "http://www.w3.org/2000/svg";
  const forecast = mode === "drawdown" ? null : options.forecast;
  let peak = capital;
  rows = rows.map(row => {
    peak = Math.max(peak, row.nav);
    return {...row, drawdown: row.nav / peak - 1};
  });
  if (options.periodDays) {
    const cutoff = new Date(rows.at(-1).date).getTime() - options.periodDays * 86400000;
    rows = rows.filter(row => new Date(row.date).getTime() >= cutoff);
  }
  const historyCount = rows.length;
  if (forecast) {
    rows = rows.concat(forecast.points.slice(1).map(point => ({
      ...point, nav: point.central, isForecast: true,
    })));
  }
  const forecastStart = historyCount - 1;
  const forecastRows = forecast ? [
    {date: rows[forecastStart].date, lower: rows[forecastStart].nav, upper: rows[forecastStart].nav},
    ...rows.slice(historyCount),
  ] : [];
  function element(tag, attrs, text) {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attrs))
      node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  const values = rows.map(row => mode === "drawdown" ? row.drawdown * 100 : row.nav);
  const width = Math.max(container.clientWidth, 240),
    height = 285;
  const left = mode === "drawdown" ? 48 : 72,
    right = 16,
    top = 28,
    bottom = 35;
  let low = Math.min(...values, ...(mode === "drawdown" ? [0] : []));
  let high = Math.max(...values, ...(mode === "drawdown" ? [0] : []));
  if (forecast) {
    low = Math.min(low, ...forecastRows.map(row => row.lower));
    high = Math.max(high, ...forecastRows.map(row => row.upper));
  }
  const padding = Math.max((high - low) * 0.1, Math.abs(high) * 0.01, 0.01);
  if (mode === "drawdown") {
    // У нулевой просадки оставляем понятную шкалу от −1% до 0%.
    low = Math.min(low - padding, -1);
    high = 0;
  } else {
    low -= padding;
    high += padding;
  }
  const dates = rows.map(row => new Date(row.date).getTime());
  const duration = Math.max(1, dates.at(-1) - dates[0]);
  const x = i => left + (dates[i] - dates[0]) / duration * (width - left - right);
  const y = (value) =>
    top + ((high - value) / (high - low)) * (height - top - bottom);
  const svg = element("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "group",
    "aria-label": forecast
      ? "История и прогноз стоимости портфеля"
      : mode === "drawdown"
        ? "Историческая просадка портфеля в процентах"
        : "Историческая стоимость портфеля в рублях",
  });
  svg.append(
    element(
      "title",
      {},
      forecast
        ? `История до ${rows[forecastStart].date.slice(0, 10)}, затем прогноз на 21 сессию. Диапазон по историческим ошибкам.`
        : `${rows[0].date.slice(0, 10)} — ${rows.at(-1).date.slice(0, 10)}. ${rows.length} наблюдений. Историю можно скачать в CSV.`,
    ),
  );
  for (let i = 0; i < 4; i++) {
    const value = low + ((high - low) * i) / 3,
      py = y(value);
    svg.append(
      element("line", {
        x1: left,
        x2: width - right,
        y1: py,
        y2: py,
        stroke: "#e5e5e5",
      }),
    );
    svg.append(
      element(
        "text",
        { x: left - 10, y: py + 4, "text-anchor": "end" },
        value.toLocaleString("ru-RU", {
          maximumFractionDigits: mode === "drawdown" ? 1 : 0,
        }) + (mode === "drawdown" ? "%" : ""),
      ),
    );
  }
  const reference = mode === "drawdown" ? 0 : capital;
  if (reference >= low && reference <= high) svg.append(element("line", {
    x1: left, x2: width - right, y1: y(reference), y2: y(reference),
    stroke: "#999999", "stroke-dasharray": "4 4",
  }));
  svg.append(
    element(
      "text",
      { x: left, y: 13 },
      mode === "drawdown" ? "Просадка, %" : "Стоимость, ₽",
    ),
  );
  function linePath(start, end) {
    return values.slice(start, end).map((value, offset) =>
      `${offset ? "L" : "M"}${x(start + offset).toFixed(2)},${y(value).toFixed(2)}`
    ).join(" ");
  }
  if (forecast) {
    const upper = forecastRows.map((row, i) => `${i ? "L" : "M"}${x(forecastStart + i)},${y(row.upper)}`).join(" ");
    const lower = forecastRows.map((row, i) => `L${x(forecastStart + i)},${y(row.lower)}`).reverse().join(" ");
    svg.append(element("path", {d: upper + " " + lower + " Z", fill: "#ededed", stroke: "none", class: "forecast-band"}));
    svg.append(element("line", {
      x1: x(forecastStart), x2: x(forecastStart), y1: top, y2: height - bottom,
      stroke: "#999999", "stroke-dasharray": "3 4", class: "forecast-divider",
    }));
    if (width - right - x(forecastStart) > 65) svg.append(element("text", {
      x: x(forecastStart) + 8, y: 13,
    }, "Прогноз"));
    svg.append(element("path", {
      d: linePath(forecastStart, rows.length), fill: "none", stroke: "#171717",
      "stroke-width": 2, "stroke-dasharray": "6 4", class: "forecast-line",
    }));
  }
  svg.append(element("path", {
    d: linePath(0, historyCount), fill: "none", stroke: "#171717",
    "stroke-width": 2, "stroke-linejoin": "round", class: "history-line",
  }));
  svg.append(
    element("circle", {
      cx: x(values.length - 1),
      cy: y(values.at(-1)),
      r: 3,
      fill: "#171717",
    }),
  );
  const ticks =
    width < 450
      ? [0, rows.length - 1]
      : [0, Math.floor((rows.length - 1) / 2), rows.length - 1];
  const shortPeriod =
    new Date(rows.at(-1).date) - new Date(rows[0].date) <= 92 * 86400000;
  for (const i of new Set(ticks))
    svg.append(
      element(
        "text",
        {
          x: x(i),
          y: height - 8,
          "text-anchor":
            i === 0 ? "start" : i === rows.length - 1 ? "end" : "middle",
        },
        new Date(rows[i].date).toLocaleDateString(
          "ru-RU",
          shortPeriod
            ? { day: "numeric", month: "short" }
            : { month: "short", year: "numeric" },
        ),
      ),
    );
  container.append(svg);
  addChartInteraction();

  function addChartInteraction() {
    const selection = element("g", {
      visibility: "hidden",
      "pointer-events": "none",
    });
    const guide = element("line", {
      y1: top,
      y2: height - bottom,
      stroke: "#777",
      "stroke-dasharray": "3 4",
    });
    const dot = element("circle", {
      r: 4,
      fill: "white",
      stroke: "#111",
      "stroke-width": 2,
    });
    selection.append(guide, dot);
    svg.append(selection);

    const tooltip = document.createElement("div");
    tooltip.className = "chart-tooltip";
    tooltip.id = (container.id || "history") + "-tooltip";
    tooltip.setAttribute("role", "tooltip");
    tooltip.hidden = true;
    container.append(tooltip);
    let selected = Math.min(
      rows.length - 1,
      Number(container.dataset.selectedIndex ?? rows.length - 1),
    );
    const surface = element("rect", {
      x: left,
      y: top,
      width: width - left - right,
      height: height - top - bottom,
      fill: "transparent",
      class: "chart-surface",
      tabindex: 0,
      role: "slider",
      "aria-label": "Дата на графике. Используйте стрелки влево и вправо",
      "aria-valuemin": 0,
      "aria-valuemax": rows.length - 1,
      "aria-valuenow": selected,
      "aria-valuetext": new Date(rows[selected].date).toLocaleDateString(
        "ru-RU",
      ),
      "aria-describedby": tooltip.id,
    });
    svg.append(surface);

    function show(index) {
      selected = Math.max(0, Math.min(rows.length - 1, index));
      container.dataset.selectedIndex = selected;
      const row = rows[selected];
      const date = new Date(row.date).toLocaleDateString("ru-RU");
      guide.setAttribute("x1", x(selected));
      guide.setAttribute("x2", x(selected));
      dot.setAttribute("cx", x(selected));
      dot.setAttribute("cy", y(values[selected]));
      selection.setAttribute("visibility", "visible");
      tooltip.replaceChildren();
      const heading = document.createElement("strong");
      heading.textContent = row.isForecast ? date + " · Прогноз" : date;
      tooltip.append(heading);
      const number = (v) =>
        v.toLocaleString("ru-RU", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        });
      const items = row.isForecast
        ? [
            ["Прогноз", number(row.nav) + " ₽"],
            ["Нижний · 10%", number(row.lower) + " ₽"],
            ["Верхний · 90%", number(row.upper) + " ₽"],
            ["К текущей стоимости", number((row.nav / forecast.initial_nav - 1) * 100) + "%"],
          ]
        : [
            ["Стоимость", number(row.nav) + " ₽"],
            ["С начала периода", number((row.nav / capital - 1) * 100) + "%"],
            ["За сессию", number(row.net_return * 100) + "%"],
            ["Просадка", number(row.drawdown * 100) + "%"],
          ];
      for (const [label, value] of items) {
        const line = document.createElement("div"),
          name = document.createElement("span"),
          amount = document.createElement("b");
        line.className = "tooltip-row";
        name.textContent = label;
        amount.textContent = value;
        line.append(name, amount);
        tooltip.append(line);
      }
      tooltip.dataset.index = selected;
      tooltip.hidden = false;
      const scale = svg.getBoundingClientRect().width / width;
      tooltip.style.left =
        Math.max(
          8,
          Math.min(
            x(selected) * scale + 12,
            container.clientWidth - tooltip.offsetWidth - 8,
          ),
        ) + "px";
      tooltip.style.top =
        Math.max(
          8,
          Math.min(
            y(values[selected]) * scale + 16,
            height * scale - tooltip.offsetHeight - bottom,
          ),
        ) + "px";
      surface.setAttribute("aria-valuenow", selected);
      surface.setAttribute(
        "aria-valuetext",
        row.isForecast
          ? `${date}, центральный ${items[0][1]}, диапазон ${items[1][1]} — ${items[2][1]}`
          : `${date}, ${items[0][1]}, просадка ${items[3][1]}`,
      );
    }
    function hide() {
      tooltip.hidden = true;
      selection.setAttribute("visibility", "hidden");
    }
    function point(event) {
      const bounds = svg.getBoundingClientRect();
      const position = ((event.clientX - bounds.left) * width) / bounds.width;
      const targetDate = dates[0] + (position - left) / (width - left - right) * duration;
      let nearest = 0;
      for (let i = 1; i < dates.length; i++) {
        if (Math.abs(dates[i] - targetDate) < Math.abs(dates[nearest] - targetDate)) nearest = i;
      }
      show(nearest);
    }
    surface.addEventListener("pointermove", point);
    surface.addEventListener("pointerdown", (event) => {
      point(event);
      surface.setPointerCapture(event.pointerId);
    });
    surface.addEventListener("pointerleave", (event) => {
      if (event.pointerType !== "touch") hide();
    });
    surface.addEventListener("pointercancel", hide);
    surface.addEventListener("focus", () => show(selected));
    surface.addEventListener("blur", hide);
    surface.addEventListener("keydown", (event) => {
      const targets = {
        ArrowLeft: selected - 1,
        ArrowRight: selected + 1,
        Home: 0,
        End: rows.length - 1,
      };
      if (event.key in targets) {
        event.preventDefault();
        show(targets[event.key]);
      }
      if (event.key === "Escape") hide();
    });
    if (hadFocus) surface.focus({ preventScroll: true });
  }
}

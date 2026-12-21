/* Небольшой локальный интерфейс: настройки → очередь → сохранённый результат. */
const $ = (selector) => document.querySelector(selector);
const form = $("#portfolio-form");
const statusNames = {
  queued: "В очереди",
  running: "Выполняется",
  succeeded: "Готово",
  failed: "Ошибка",
  cancelled: "Отменено",
  needs_review: "Нужна проверка",
};
const presetNames = {
  conservative: "Консервативный",
  balanced: "Сбалансированный",
  aggressive: "Агрессивный",
  custom: "Свой профиль",
};
let bootstrap, selectedId, details, editingId, pendingVersion, calculationOptions;
let pollTimer,
  requestNumber = 0,
  chartRows = [],
  chartCapital = 0;
let updateTimer, selectedUpdateId, pendingDataSnapshot;
let redrawChart;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}
function dateText(value) {
  return new Date(value).toLocaleDateString("ru-RU");
}
function money(value) {
  return (
    Number(value).toLocaleString("ru-RU", { maximumFractionDigits: 0 }) + " ₽"
  );
}
function percent(value) {
  return value == null
    ? "—"
    : (value * 100).toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + "%";
}
function errorBox(selector, message = "") {
  $(selector).textContent = message;
  $(selector).hidden = !message;
}
async function api(path, body) {
  const options = { credentials: "same-origin" };
  if (body !== undefined) {
    options.method = "POST";
    options.headers = {
      "Content-Type": "application/json",
      "X-CSRF-Token": bootstrap.csrf,
    };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (response.status === 401) window.location.assign("/login");
  const result = await response.json();
  if (!response.ok)
    throw new Error(result.error || "Не удалось выполнить запрос");
  return result;
}
function badge(status) {
  return node("span", statusNames[status] || status, `badge ${status}`);
}
function action(text, handler, className) {
  const button = node("button", text, className);
  button.type = "button";
  button.addEventListener("click", () =>
    Promise.resolve(handler()).catch((error) =>
      errorBox("#global-error", error.message),
    ),
  );
  return button;
}

async function loadBootstrap(snapshotId) {
  bootstrap = await api(
    "/api/bootstrap" +
      (snapshotId ? "?snapshot_id=" + encodeURIComponent(snapshotId) : ""),
  );
  const source = bootstrap.source;
  $("#source-note").textContent = source
    ? `Данные по ${dateText(source.end)}` +
      (Date.now() - new Date(source.end) > 7 * 86400000
        ? " · Требуют обновления"
        : "")
    : "Нет данных для расчёта";
  $("#create").disabled = !source;
  $("#update-data").disabled = !bootstrap.can_manage_updates || !source;
  $("#nav-portfolios").disabled = false;
  $("#nav-admin").disabled = false;
  if ($("#empty-create")) $("#empty-create").disabled = !source;
  renderPortfolios();
}
$("#nav-portfolios").addEventListener("click", () => {
  $("#create").hidden = false;
  $("#update-data").hidden = true;
  clearTimeout(updateTimer);
  $("#portfolios-panel").hidden = false;
  $("#admin-panel").hidden = true;
  $("#page-title").textContent = "Мои портфели";
  $("#nav-portfolios").classList.add("active");
  $("#nav-admin").classList.remove("active");
  if (redrawChart) redrawChart();
});
async function initialize() {
  await loadBootstrap();
  if (bootstrap.portfolios.length)
    await selectPortfolio(bootstrap.portfolios[0].portfolio_id);
  else renderEmpty();
}
window.addEventListener("DOMContentLoaded", () => initialize().catch((error) => {
  errorBox("#global-error", error.message);
  $("#detail").replaceChildren(
    node("p", "Не удалось загрузить портфели. Обновите страницу.", "muted"),
  );
  if (!bootstrap) $("#source-note").textContent = "Данные не загружены";
}));

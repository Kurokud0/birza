/* Экран истории, обновление входных данных и журналы. */
async function showAdmin() {
  $("#create").hidden = true;
  $("#update-data").hidden = !bootstrap.can_manage_updates;
  $("#portfolios-panel").hidden = true;
  $("#admin-panel").hidden = false;
  $("#page-title").textContent = "История";
  $("#nav-portfolios").classList.remove("active");
  $("#nav-admin").classList.add("active");
  renderSourceSummary();
  const result = await api("/api/jobs");
  const table = $("#jobs-table");
  table.replaceChildren();
  $("#admin-log").hidden = true;
  if (!result.jobs.length) {
    const row = node("tr"),
      cell = node("td", "Заданий пока нет", "muted");
    cell.colSpan = 4;
    row.append(cell);
    table.append(row);
  }
  for (const job of result.jobs) {
    const row = node("tr");
    row.append(node("td", dateText(job.created_at)));
    const status = node("td");
    status.append(badge(job.status));
    row.append(
      status,
      node("td", Math.round(job.progress * 100) + "%", "number"),
    );
    const log = node("td");
    log.append(
      action("Открыть", async () => {
        const result = await api("/api/jobs/" + job.job_id);
        $("#admin-log").hidden = false;
        $("#admin-log").textContent =
          `Задание ${job.job_id}\n${result.job.error || ""}\n${logsText(result.logs)}`;
      }),
    );
    row.append(log);
    table.append(row);
  }
  await refreshUpdates();
}

function renderSourceSummary() {
  const summary = $("#catalog-summary");
  summary.replaceChildren();
  if (bootstrap.source) {
    const source = bootstrap.source;
    summary.append(
      node("h3", "История рынка"),
      node(
        "p",
        `${source.instruments.length} компаний · ${dateText(source.start)} — ${dateText(source.end)}`,
      ),
    );
  }
}

async function refreshUpdates() {
  clearTimeout(updateTimer);
  const result = await api("/api/data-updates");
  const table = $("#updates-table");
  table.replaceChildren();
  const active = result.updates.some((item) =>
    ["queued", "running"].includes(item.status),
  );
  $("#update-data").disabled = !bootstrap.can_manage_updates || active || !bootstrap.source;
  if (!result.updates.length) {
    const row = node("tr"),
      cell = node("td", "Обновлений пока нет", "muted");
    cell.colSpan = 4;
    row.append(cell);
    table.append(row);
  }
  for (const item of result.updates) {
    const row = node("tr"),
      status = node("td");
    status.append(badge(item.status));
    if (["queued", "running"].includes(item.status))
      status.append(node("p", Math.round(item.progress * 100) + "%", "hint"));
    row.append(
      node("td", dateText(item.created_at)),
      status,
      node("td", item.message, "update-message"),
    );
    const controls = node("td");
    controls.append(
      action("Открыть", async () => {
        selectedUpdateId = item.update_id;
        await showUpdateLog();
      }),
    );
    if (bootstrap.can_manage_updates && item.status === "queued")
      controls.append(
        action("Отменить", async () => {
          await api("/api/data-updates/" + item.update_id + "/cancel", {});
          await refreshUpdates();
        }),
      );
    if (
      bootstrap.can_manage_updates &&
      item.status === "running" &&
      item.heartbeat &&
      Date.now() - new Date(item.heartbeat) > 600000
    )
      controls.append(
        action("Снять зависшее", async () => {
          await api("/api/data-updates/" + item.update_id + "/release", {});
          await refreshUpdates();
        }),
      );
    row.append(controls);
    table.append(row);
  }
  const latest = result.updates[0];
  if (
    latest?.status === "succeeded" &&
    latest.snapshot_id &&
    latest.snapshot_id !== bootstrap.source?.snapshot_id
  ) {
    if ($("#editor").open) pendingDataSnapshot = latest.snapshot_id;
    else {
      await loadBootstrap(latest.snapshot_id);
      renderSourceSummary();
    }
  }
  if (selectedUpdateId) await showUpdateLog();
  if (active && !$("#admin-panel").hidden)
    updateTimer = setTimeout(
      () =>
        refreshUpdates().catch((error) =>
          errorBox("#global-error", error.message),
        ),
      2000,
    );
}

async function showUpdateLog() {
  const result = await api("/api/data-updates/" + selectedUpdateId);
  $("#update-log").hidden = false;
  $("#update-log").textContent =
    `${statusNames[result.update.status]}: ${result.update.message}\n${logsText(result.logs)}`;
}

$("#update-data").addEventListener("click", async () => {
  $("#update-data").disabled = true;
  errorBox("#global-error");
  try {
    const result = await api("/api/data-updates", {});
    selectedUpdateId = result.update_id;
    await refreshUpdates();
  } catch (error) {
    $("#update-data").disabled = false;
    errorBox("#global-error", error.message);
  }
});
$("#nav-admin").addEventListener("click", () =>
  showAdmin().catch((error) => errorBox("#global-error", error.message)),
);
$("#refresh-admin").addEventListener("click", () =>
  showAdmin().catch((error) => errorBox("#global-error", error.message)),
);

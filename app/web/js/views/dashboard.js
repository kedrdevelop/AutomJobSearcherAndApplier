import { apiRequest, showSnackbar } from "../api.js";
import { escapeHtml } from "../main.js";

export async function renderDashboardView(container, ctx) {
  const statusData = await apiRequest("/api/pipeline/status");
  const counts = statusData.counts || {};
  const runner = statusData.runner || {};
  const runs = statusData.runs || [];

  container.innerHTML = `
    <div class="grid-kpi">
      <div class="md-card-tonal">
        <div class="body-medium muted">Всего вакансий</div>
        <div class="kpi-value">${counts.total ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">Черновики писем</div>
        <div class="kpi-value">${counts.draft_ready ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">Одобрено к подаче</div>
        <div class="kpi-value">${counts.approved ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">Подано</div>
        <div class="kpi-value">${counts.applied ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">Нужна проверка</div>
        <div class="kpi-value">${counts.needs_manual ?? 0}</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">Управление пайплайном</h2>
        <p class="body-medium muted" style="margin-bottom: 16px;">
          Поиск и оценка работают в фоне (Scout -> Evaluator -> Writer). Подача открывает локальный Chrome через browser-use.
        </p>
        <div class="btn-row">
          <button id="btn-run-discover" class="btn btn-filled" ${runner.running ? "disabled" : ""} type="button">
            <span class="material-symbols-outlined">search</span>
            Запустить поиск и подготовку
          </button>
          <button id="btn-run-apply" class="btn btn-tonal" ${runner.running ? "disabled" : ""} type="button">
            <span class="material-symbols-outlined">send</span>
            Подать одобренные (${counts.approved ?? 0})
          </button>
          <a class="btn btn-outlined" href="/api/jobs/export.csv" download="applications.csv">
            <span class="material-symbols-outlined">download</span>
            CSV
          </a>
        </div>

        <h3 class="title-medium" style="margin-top: 24px;">Последние запуски</h3>
        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr><th>Тип</th><th>Статус</th><th>Сводка</th></tr>
            </thead>
            <tbody>
              ${
                runs.length
                  ? runs
                      .map(
                        (r) => `<tr>
                          <td>${escapeHtml(r.run_type)}</td>
                          <td><span class="status-chip">${escapeHtml(r.status)}</span></td>
                          <td>${escapeHtml(r.summary || r.started_at)}</td>
                        </tr>`
                      )
                      .join("")
                  : '<tr><td colspan="3" class="muted">Запусков пока не было</td></tr>'
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="md-card">
        <h2 class="title-medium">Лента событий в реальном времени</h2>
        <div id="activity-log" class="activity-log">
          ${
            ctx.state.logs.length
              ? ctx.state.logs.map((l) => `<div class="log-line">${escapeHtml(l)}</div>`).join("")
              : '<div class="muted">Ожидание событий от агентов...</div>'
          }
        </div>
      </div>
    </div>
  `;

  document.getElementById("btn-run-discover").addEventListener("click", async () => {
    try {
      await apiRequest("/api/pipeline/discover", { method: "POST" });
      showSnackbar("Запущен поиск и подготовка писем");
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-run-apply").addEventListener("click", async () => {
    try {
      await apiRequest("/api/pipeline/apply", { method: "POST", body: {} });
      showSnackbar("Запущена подача одобренных вакансий");
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

import { apiRequest, showSnackbar } from "../api.js";
import { t } from "../i18n.js";
import { escapeHtml } from "../main.js";

export async function renderDashboardView(container, ctx) {
  const statusData = await apiRequest("/api/pipeline/status");
  const counts = statusData.counts || {};
  const runner = statusData.runner || {};
  const runs = statusData.runs || [];

  container.innerHTML = `
    <div class="grid-kpi">
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_total"))}</div>
        <div class="kpi-value">${counts.total ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_evaluated"))}</div>
        <div class="kpi-value">${counts.evaluated ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_drafts"))}</div>
        <div class="kpi-value">${counts.draft_ready ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_approved"))}</div>
        <div class="kpi-value">${counts.approved ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_applied"))}</div>
        <div class="kpi-value">${counts.applied ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_manual"))}</div>
        <div class="kpi-value">${counts.needs_manual ?? 0}</div>
      </div>
    </div>

    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("pipeline_controls"))}</h2>
        <p class="body-medium muted" style="margin-bottom: 16px;">
          ${escapeHtml(t("pipeline_desc"))}
        </p>
        <div class="btn-row">
          <button id="btn-run-discover" class="btn btn-filled" ${runner.running ? "disabled" : ""} type="button">
            <span class="material-symbols-outlined">travel_explore</span>
            ${escapeHtml(t("btn_run_discover"))}
          </button>
          <button id="btn-run-write-cl" class="btn btn-tonal" ${runner.running ? "disabled" : ""} type="button">
            <span class="material-symbols-outlined">edit_document</span>
            ${escapeHtml(t("btn_run_write_cl", { count: counts.evaluated ?? 0 }))}
          </button>
          <button id="btn-run-apply" class="btn btn-tonal" ${runner.running ? "disabled" : ""} type="button">
            <span class="material-symbols-outlined">send</span>
            ${escapeHtml(t("btn_run_apply", { count: counts.approved ?? 0 }))}
          </button>
          <a class="btn btn-outlined" href="/api/jobs/export.csv" download="applications.csv">
            <span class="material-symbols-outlined">download</span>
            ${escapeHtml(t("btn_csv"))}
          </a>
        </div>

        <div style="display:flex; flex-wrap:wrap; align-items:center; gap:16px; margin-top: 14px;">
          <label style="display:flex; align-items:center; gap:8px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant);">
            ${escapeHtml(t("lbl_max_jobs"))}
            <input id="input-max-jobs" type="number" min="1" max="50" value="5" style="width:72px; padding:6px 10px; border-radius:8px; border:1px solid var(--md-sys-color-outline); background:var(--md-sys-color-surface-container-highest); color:var(--md-sys-color-on-surface); font:inherit;" />
          </label>
          <label style="display:flex; align-items:center; gap:10px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant); cursor: pointer;">
            <input type="checkbox" id="chk-sources-only" />
            ${escapeHtml(t("chk_sources_only"))}
          </label>
        </div>

        <h3 class="title-medium" style="margin-top: 24px;">${escapeHtml(t("recent_runs"))}</h3>
        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr><th>${escapeHtml(t("col_type"))}</th><th>${escapeHtml(t("col_status"))}</th><th>${escapeHtml(t("col_summary"))}</th></tr>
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
                  : `<tr><td colspan="3" class="muted">${escapeHtml(t("no_runs"))}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("live_feed"))}</h2>
        <div id="activity-log" class="activity-log">
          ${
            ctx.state.logs.length
              ? ctx.state.logs.map((l) => `<div class="log-line">${escapeHtml(l)}</div>`).join("")
              : `<div class="muted">${escapeHtml(t("waiting_events"))}</div>`
          }
        </div>
      </div>
    </div>
  `;

  document.getElementById("btn-run-discover").addEventListener("click", async () => {
    const sourcesOnly = document.getElementById("chk-sources-only")?.checked;
    const rawLimit = Number(document.getElementById("input-max-jobs")?.value || 5);
    const max_jobs = Math.min(50, Math.max(1, Number.isFinite(rawLimit) ? rawLimit : 5));
    const mode = sourcesOnly ? "sources_only" : "auto";
    try {
      await apiRequest("/api/pipeline/discover", {
        method: "POST",
        body: { mode, max_jobs },
      });
      showSnackbar(t("snack_discover_started"));
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-run-write-cl").addEventListener("click", async () => {
    try {
      await apiRequest("/api/pipeline/write-cl", { method: "POST", body: {} });
      showSnackbar(t("snack_write_cl_started"));
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-run-apply").addEventListener("click", async () => {
    try {
      await apiRequest("/api/pipeline/apply", { method: "POST", body: {} });
      showSnackbar(t("snack_apply_started"));
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

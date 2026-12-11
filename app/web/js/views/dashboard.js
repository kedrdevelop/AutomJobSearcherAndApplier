import { apiRequest, showSnackbar } from "../api.js";
import { t } from "../i18n.js";
import { escapeHtml } from "../main.js";

export async function renderDashboardView(container, ctx) {
  const [statusData, settingsRes] = await Promise.all([
    apiRequest("/api/pipeline/status"),
    apiRequest("/api/settings"),
  ]);
  const counts = statusData.counts || {};
  const runner = statusData.runner || {};
  const runs = statusData.runs || [];
  const settings = settingsRes.settings || {};
  const latestRun = runs[0] || null;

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
        <div class="body-medium muted">${escapeHtml(t("kpi_applied"))}</div>
        <div class="kpi-value">${counts.applied ?? 0}</div>
      </div>
      <div class="md-card-tonal">
        <div class="body-medium muted">${escapeHtml(t("kpi_skipped"))}</div>
        <div class="kpi-value">${counts.skipped ?? 0}</div>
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
          <button id="btn-open-jobs-view" class="btn btn-tonal" type="button">
            <span class="material-symbols-outlined">list_alt</span>
            ${escapeHtml(t("btn_open_jobs"))}
          </button>
          <a class="btn btn-outlined" href="/api/jobs/export.csv" download="applications.csv">
            <span class="material-symbols-outlined">download</span>
            ${escapeHtml(t("btn_csv"))}
          </a>
        </div>

        <div style="display:flex; flex-wrap:wrap; align-items:center; gap:16px; margin-top: 16px;">
          <label style="display:flex; align-items:center; gap:8px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant);">
            ${escapeHtml(t("lbl_max_age_days"))}
            <input id="input-max-age-days" type="number" min="1" max="30" value="${escapeHtml(settings.max_age_days ?? 2)}" style="width:72px; padding:6px 10px; border-radius:8px; border:1px solid var(--md-sys-color-outline); background:var(--md-sys-color-surface-container-highest); color:var(--md-sys-color-on-surface); font:inherit;" />
          </label>
          <label style="display:flex; align-items:center; gap:8px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant);">
            ${escapeHtml(t("lbl_max_jobs"))}
            <input id="input-max-jobs" type="number" min="1" max="50" value="${escapeHtml(settings.max_jobs_default ?? 10)}" style="width:72px; padding:6px 10px; border-radius:8px; border:1px solid var(--md-sys-color-outline); background:var(--md-sys-color-surface-container-highest); color:var(--md-sys-color-on-surface); font:inherit;" />
          </label>
        </div>

        <div style="display:flex; flex-direction:column; gap:10px; margin-top: 14px;">
          <label style="display:flex; align-items:center; gap:10px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant); cursor: pointer;">
            <input type="checkbox" id="chk-direct-only" ${settings.only_direct_links ? "checked" : ""} />
            ${escapeHtml(t("chk_only_direct"))}
          </label>
          <label style="display:flex; align-items:center; gap:10px; font-size:13.5px; color: var(--md-sys-color-on-surface-variant); cursor: pointer;">
            <input type="checkbox" id="chk-sources-only" />
            ${escapeHtml(t("chk_sources_only"))}
          </label>
        </div>

        ${
          latestRun && latestRun.summary
            ? `<div class="md-card-tonal" style="margin-top: 18px; padding: 14px 16px;">
                <div style="font-size:12px; text-transform:uppercase; letter-spacing:0.04em;" class="muted">${escapeHtml(t("latest_result"))} (${escapeHtml(latestRun.status)})</div>
                <div class="body-medium" style="margin-top:4px; font-weight:500;">${escapeHtml(latestRun.summary)}</div>
              </div>`
            : ""
        }

        <h3 class="title-medium" style="margin-top: 22px;">${escapeHtml(t("recent_runs"))}</h3>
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

  document.getElementById("btn-open-jobs-view").addEventListener("click", () => {
    ctx.switchView("jobs");
  });

  document.getElementById("btn-run-discover").addEventListener("click", async () => {
    const sourcesOnly = document.getElementById("chk-sources-only")?.checked;
    const onlyDirectLinks = Boolean(document.getElementById("chk-direct-only")?.checked);
    const rawLimit = Number(document.getElementById("input-max-jobs")?.value || 10);
    const rawDays = Number(document.getElementById("input-max-age-days")?.value || 2);
    const max_jobs = Math.min(50, Math.max(1, Number.isFinite(rawLimit) ? rawLimit : 10));
    const max_age_days = Math.min(30, Math.max(1, Number.isFinite(rawDays) ? rawDays : 2));
    const mode = sourcesOnly ? "sources_only" : "auto";
    try {
      await apiRequest("/api/pipeline/discover", {
        method: "POST",
        body: { mode, max_jobs, max_age_days, only_direct_links: onlyDirectLinks },
      });
      showSnackbar(t("snack_discover_started"));
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

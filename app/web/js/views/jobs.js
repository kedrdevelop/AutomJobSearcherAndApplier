import { apiRequest, showSnackbar } from "../api.js";
import { getStatusLabels, t } from "../i18n.js";
import { escapeHtml } from "../main.js";

export async function renderJobsView(container) {
  let currentFilter = "";
  const selectedIds = new Set();

  async function loadAndDraw() {
    const statusLabels = getStatusLabels();
    const query = currentFilter ? `?status=${encodeURIComponent(currentFilter)}` : "";
    const data = await apiRequest(`/api/jobs${query}`);
    const jobs = data.jobs || [];
    const visibleIds = new Set(jobs.map((j) => j.id));
    for (const id of [...selectedIds]) {
      if (!visibleIds.has(id)) selectedIds.delete(id);
    }

    const selectedList = [...selectedIds];
    const allChecked = jobs.length > 0 && selectedList.length === jobs.length;

    container.innerHTML = `
      <div class="md-card" style="margin-bottom: 16px;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px;">
          <div class="btn-row">
            <select id="jobs-status-filter" style="height:40px; border-radius:20px; padding:0 14px; border:1px solid var(--md-sys-color-outline); background:var(--md-sys-color-surface-container-highest); color:var(--md-sys-color-on-surface);">
              <option value="">${escapeHtml(t("all_statuses", { count: data.counts?.total ?? 0 }))}</option>
              ${Object.entries(statusLabels)
                .map(
                  ([key, label]) =>
                    `<option value="${key}" ${currentFilter === key ? "selected" : ""}>${escapeHtml(label)} (${data.counts?.[key] ?? 0})</option>`
                )
                .join("")}
            </select>
            <button id="btn-add-job-toggle" class="btn btn-tonal" type="button">
              <span class="material-symbols-outlined">add</span>
              ${escapeHtml(t("btn_add_job"))}
            </button>
          </div>
          <a class="btn btn-outlined" href="/api/jobs/export.csv" download="applications.csv">
            <span class="material-symbols-outlined">download</span>
            ${escapeHtml(t("btn_download_csv"))}
          </a>
        </div>

        <form id="add-job-form" class="form-grid hidden" style="margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--md-sys-color-outline-variant);">
          <div class="field"><label>${escapeHtml(t("lbl_job_title"))}</label><input name="title" required placeholder="Content Creator" /></div>
          <div class="field"><label>${escapeHtml(t("lbl_job_url"))}</label><input name="url" type="url" required placeholder="https://..." /></div>
          <div class="field"><label>${escapeHtml(t("lbl_company"))}</label><input name="company" placeholder="Company GmbH" /></div>
          <div class="field"><label>${escapeHtml(t("lbl_location"))}</label><input name="location" placeholder="Remote / Hybrid" /></div>
          <div class="btn-row" style="grid-column: 1 / -1;">
            <button class="btn btn-filled" type="submit">${escapeHtml(t("btn_save_job"))}</button>
          </div>
        </form>
      </div>

      ${
        selectedList.length
          ? `<div class="bulk-action-bar" id="jobs-bulk-bar">
              <div class="btn-row">
                <span class="status-chip status-draft_ready">${escapeHtml(t("selected_count", { count: selectedList.length }))}</span>
                <button id="btn-clear-selection" class="btn btn-text" type="button">${escapeHtml(t("btn_clear_selection"))}</button>
              </div>
              <div class="btn-row">
                <button id="btn-bulk-found" class="btn btn-tonal" type="button">
                  <span class="material-symbols-outlined">travel_explore</span>
                  ${escapeHtml(t("btn_mark_found"))}
                </button>
                <button id="btn-bulk-applied" class="btn btn-filled" type="button">
                  <span class="material-symbols-outlined">done_all</span>
                  ${escapeHtml(t("btn_mark_applied"))}
                </button>
                <button id="btn-bulk-delete" class="btn btn-danger" type="button">
                  <span class="material-symbols-outlined">delete</span>
                  ${escapeHtml(t("btn_bulk_delete"))}
                </button>
              </div>
            </div>`
          : ""
      }

      <div class="md-card">
        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr>
                <th style="width:42px;">
                  <input id="jobs-select-all" class="md-checkbox" type="checkbox" ${allChecked ? "checked" : ""} aria-label="Select all visible jobs" />
                </th>
                <th>${escapeHtml(t("col_role"))}</th>
                <th>${escapeHtml(t("col_company"))}</th>
                <th>${escapeHtml(t("col_reason"))}</th>
                <th>${escapeHtml(t("col_status"))}</th>
                <th>${escapeHtml(t("col_actions"))}</th>
              </tr>
            </thead>
            <tbody>
              ${
                jobs.length
                  ? jobs
                      .map((job) => {
                        const isSelected = selectedIds.has(job.id);
                        const reasonText =
                          job.fit_reason ||
                          (job.dealbreakers?.length ? job.dealbreakers.join("; ") : "-");
                        const isDirect = job.is_direct_link !== false;
                        const linkBadge = isDirect
                          ? `<span class="status-chip status-approved">${escapeHtml(t("badge_direct_link"))}</span>`
                          : `<span class="status-chip">${escapeHtml(t("badge_aggregator"))}</span>`;
                        const boardBadge = job.source_board
                          ? `<span class="status-chip">${escapeHtml(job.source_board)}</span>`
                          : "";
                        const postedChip = job.posted_at
                          ? `<span class="status-chip">${escapeHtml(job.posted_at)}</span>`
                          : "";
                        const scoreLabel = job.fit_score != null ? ` (${job.fit_score})` : "";
                        return `<tr class="${isSelected ? "row-selected" : ""}">
                          <td>
                            <input class="md-checkbox job-select-cb" type="checkbox" data-id="${job.id}" ${isSelected ? "checked" : ""} aria-label="Select job ${job.id}" />
                          </td>
                          <td>
                            <div style="font-weight:500;">${escapeHtml(job.title)}${escapeHtml(scoreLabel)}</div>
                            <div style="display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-top:6px;">
                              ${linkBadge}
                              ${boardBadge}
                              <a href="${escapeHtml(job.url)}" target="_blank" rel="noopener" class="body-medium" style="font-weight:500;">${escapeHtml(t("open_vacancy"))}</a>
                            </div>
                          </td>
                          <td>${escapeHtml(job.company || "-")}<div class="body-medium muted">${escapeHtml(job.location || "")}</div></td>
                          <td style="max-width:360px;">
                            ${postedChip ? `<div style="margin-bottom:4px;">${postedChip}</div>` : ""}
                            <div class="body-medium">${escapeHtml(reasonText)}</div>
                          </td>
                          <td><span class="status-chip status-${escapeHtml(job.status)}">${escapeHtml(statusLabels[job.status] || job.status)}</span></td>
                          <td>
                            <div class="btn-row" style="flex-wrap:nowrap;">
                              <button class="btn btn-text btn-open-job" data-id="${job.id}" type="button">${escapeHtml(t("open"))}</button>
                              <button class="icon-btn btn-row-applied" data-id="${job.id}" type="button" title="${escapeHtml(t("btn_mark_applied"))}">
                                <span class="material-symbols-outlined">done_all</span>
                              </button>
                              <button class="icon-btn btn-row-delete" data-id="${job.id}" type="button" style="color: var(--md-sys-color-error);" title="${escapeHtml(t("delete"))}">
                                <span class="material-symbols-outlined">delete</span>
                              </button>
                            </div>
                          </td>
                        </tr>`;
                      })
                      .join("")
                  : `<tr><td colspan="6" class="muted">${escapeHtml(t("no_jobs"))}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    `;

    const selectAllCb = document.getElementById("jobs-select-all");
    if (selectAllCb) {
      selectAllCb.indeterminate = selectedList.length > 0 && selectedList.length < jobs.length;
      selectAllCb.addEventListener("change", () => {
        if (selectAllCb.checked) {
          jobs.forEach((j) => selectedIds.add(j.id));
        } else {
          selectedIds.clear();
        }
        loadAndDraw();
      });
    }

    container.querySelectorAll(".job-select-cb").forEach((cb) => {
      cb.addEventListener("change", () => {
        const id = Number(cb.dataset.id);
        if (cb.checked) selectedIds.add(id);
        else selectedIds.delete(id);
        loadAndDraw();
      });
    });

    if (selectedList.length) {
      document.getElementById("btn-clear-selection").addEventListener("click", () => {
        selectedIds.clear();
        loadAndDraw();
      });

      const runBulkStatus = async (status) => {
        try {
          const res = await apiRequest("/api/jobs/bulk-update", {
            method: "POST",
            body: { job_ids: [...selectedIds], status },
          });
          showSnackbar(t("snack_bulk_updated", { count: res.updated_count ?? selectedIds.size }));
          await loadAndDraw();
        } catch (err) {
          showSnackbar(err.message);
        }
      };

      document.getElementById("btn-bulk-found").addEventListener("click", () => runBulkStatus("evaluated"));
      document.getElementById("btn-bulk-applied").addEventListener("click", () => runBulkStatus("applied"));

      document.getElementById("btn-bulk-delete").addEventListener("click", async () => {
        const ids = [...selectedIds];
        if (!window.confirm(t("confirm_delete_many", { count: ids.length }))) return;
        try {
          const res = await apiRequest("/api/jobs/bulk-delete", {
            method: "POST",
            body: { job_ids: ids },
          });
          ids.forEach((id) => selectedIds.delete(id));
          showSnackbar(t("snack_bulk_deleted", { count: res.deleted_count ?? ids.length }));
          await loadAndDraw();
        } catch (err) {
          showSnackbar(err.message);
        }
      });
    }

    document.getElementById("jobs-status-filter").addEventListener("change", (e) => {
      currentFilter = e.target.value;
      loadAndDraw();
    });

    document.getElementById("btn-add-job-toggle").addEventListener("click", () => {
      document.getElementById("add-job-form").classList.toggle("hidden");
    });

    document.getElementById("add-job-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await apiRequest("/api/jobs", {
          method: "POST",
          body: Object.fromEntries(fd.entries()),
        });
        showSnackbar(t("snack_job_added"));
        await loadAndDraw();
      } catch (err) {
        showSnackbar(err.message);
      }
    });

    container.querySelectorAll(".btn-open-job").forEach((btn) => {
      btn.addEventListener("click", () => openJobDrawer(Number(btn.dataset.id), loadAndDraw));
    });

    container.querySelectorAll(".btn-row-applied").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await apiRequest(`/api/jobs/${Number(btn.dataset.id)}`, {
            method: "PATCH",
            body: { status: "applied" },
          });
          showSnackbar(t("snack_bulk_updated", { count: 1 }));
          await loadAndDraw();
        } catch (err) {
          showSnackbar(err.message);
        }
      });
    });

    container.querySelectorAll(".btn-row-delete").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!window.confirm(t("confirm_delete_one"))) return;
        const id = Number(btn.dataset.id);
        try {
          await apiRequest(`/api/jobs/${id}`, { method: "DELETE" });
          selectedIds.delete(id);
          showSnackbar(t("snack_job_deleted"));
          await loadAndDraw();
        } catch (err) {
          showSnackbar(err.message);
        }
      });
    });
  }

  await loadAndDraw();
}

async function openJobDrawer(jobId, onUpdated) {
  const statusLabels = getStatusLabels();
  const [{ job }, profileRes] = await Promise.all([
    apiRequest(`/api/jobs/${jobId}`),
    apiRequest("/api/profile"),
  ]);
  const cvs = profileRes.cvs || [];
  const backdrop = document.getElementById("job-drawer-backdrop");
  document.getElementById("drawer-job-title").textContent = job.title;
  document.getElementById("drawer-job-meta").textContent =
    `${job.company || t("no_company")} | ${job.posted_at || "-"} | ${job.source_board || "-"} | Fit: ${job.fit_score ?? "-"}`;

  const body = document.getElementById("drawer-body");
  body.innerHTML = `
    <div class="form-grid">
      <div class="field">
        <label>${escapeHtml(t("col_status"))}</label>
        <select id="drawer-status">
          ${Object.entries(statusLabels)
            .map(
              ([key, label]) =>
                `<option value="${key}" ${job.status === key ? "selected" : ""}>${escapeHtml(label)}</option>`
            )
            .join("")}
        </select>
      </div>
      <div class="field">
        <label>${escapeHtml(t("drawer_language"))}</label>
        <input id="drawer-language" value="${escapeHtml(job.language || "")}" placeholder="de / en" />
      </div>
      <div class="field">
        <label>${escapeHtml(t("drawer_posted_at"))}</label>
        <input id="drawer-posted-at" value="${escapeHtml(job.posted_at || "")}" placeholder="2026-12-10" />
      </div>
      <div class="field">
        <label>${escapeHtml(t("drawer_selected_cv"))}</label>
        <select id="drawer-selected-cv">
          <option value="">${escapeHtml(t("cv_auto"))}</option>
          ${cvs
            .map(
              (cv) =>
                `<option value="${escapeHtml(cv.filename)}" ${job.selected_cv_filename === cv.filename ? "selected" : ""}>${escapeHtml(cv.label || cv.filename)} (${escapeHtml(cv.language)})</option>`
            )
            .join("")}
        </select>
      </div>
    </div>

    <div class="field">
      <label>${escapeHtml(t("drawer_job_url"))}</label>
      <input id="drawer-url" type="url" value="${escapeHtml(job.url || "")}" />
    </div>

    <div class="field">
      <label>${escapeHtml(t("drawer_fit_reason"))}</label>
      <textarea id="drawer-fit-reason" style="min-height:80px;">${escapeHtml(job.fit_reason || "")}</textarea>
    </div>

    <div class="field">
      <label>${escapeHtml(t("drawer_notes"))}</label>
      <textarea id="drawer-notes" style="min-height:80px;">${escapeHtml(job.notes || "")}</textarea>
    </div>

    <div class="btn-row" style="justify-content: space-between; margin-top: 8px;">
      <div class="btn-row">
        <button id="btn-save-job" class="btn btn-filled" type="button">${escapeHtml(t("save"))}</button>
        <a class="btn btn-tonal" href="${escapeHtml(job.url)}" target="_blank" rel="noopener">${escapeHtml(t("open_vacancy"))}</a>
      </div>
      <button id="btn-delete-job" class="btn btn-text" style="color: var(--md-sys-color-error);" type="button">${escapeHtml(t("delete"))}</button>
    </div>
  `;

  backdrop.classList.remove("hidden");

  document.getElementById("btn-save-job").addEventListener("click", async () => {
    try {
      await apiRequest(`/api/jobs/${job.id}`, {
        method: "PATCH",
        body: {
          status: document.getElementById("drawer-status").value,
          url: document.getElementById("drawer-url").value,
          language: document.getElementById("drawer-language").value,
          posted_at: document.getElementById("drawer-posted-at").value,
          fit_reason: document.getElementById("drawer-fit-reason").value,
          selected_cv_filename: document.getElementById("drawer-selected-cv").value,
          notes: document.getElementById("drawer-notes").value,
        },
      });
      showSnackbar(t("snack_job_saved"));
      await onUpdated();
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-delete-job").addEventListener("click", async () => {
    try {
      await apiRequest(`/api/jobs/${job.id}`, { method: "DELETE" });
      backdrop.classList.add("hidden");
      showSnackbar(t("snack_job_deleted"));
      await onUpdated();
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

import { apiRequest, showSnackbar } from "../api.js";
import { t } from "../i18n.js";
import { escapeHtml } from "../main.js";

export async function renderSettingsView(container) {
  const [settingsRes, sourcesRes] = await Promise.all([
    apiRequest("/api/settings"),
    apiRequest("/api/sources"),
  ]);
  const settings = settingsRes.settings || {};
  const priorities = settings.search_priorities || {};
  const sources = sourcesRes.sources || [];

  container.innerHTML = `
    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("sources_heading"))}</h2>
        <p class="body-medium muted" style="margin-bottom: 14px;">
          ${escapeHtml(t("sources_desc"))}
        </p>

        <form id="source-add-form" class="form-grid" style="margin-bottom: 16px;">
          <div class="field"><label>${escapeHtml(t("lbl_source_name"))}</label><input name="name" required placeholder="Company Careers" /></div>
          <div class="field"><label>${escapeHtml(t("lbl_source_url"))}</label><input name="url" type="url" required placeholder="https://..." /></div>
          <div class="field">
            <label>${escapeHtml(t("lbl_source_type"))}</label>
            <select name="source_type">
              <option value="career_page">${escapeHtml(t("type_career"))}</option>
              <option value="job_board">${escapeHtml(t("type_board"))}</option>
            </select>
          </div>
          <div class="btn-row" style="align-items:flex-end;">
            <button class="btn btn-filled" type="submit">${escapeHtml(t("btn_add"))}</button>
            <button id="btn-import-examples" class="btn btn-tonal" type="button">${escapeHtml(t("btn_import_examples"))}</button>
          </div>
        </form>

        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr><th>${escapeHtml(t("col_active"))}</th><th>${escapeHtml(t("col_source"))}</th><th>${escapeHtml(t("lbl_source_type"))}</th><th></th></tr>
            </thead>
            <tbody>
              ${
                sources.length
                  ? sources
                      .map(
                        (s) => `<tr>
                          <td>
                            <input type="checkbox" class="chk-source-enabled" data-id="${s.id}" ${s.enabled ? "checked" : ""} />
                          </td>
                          <td>
                            <div style="font-weight:500;">${escapeHtml(s.name)}</div>
                            <div class="body-medium muted">${escapeHtml(s.url)}</div>
                          </td>
                          <td>${escapeHtml(s.source_type)}</td>
                          <td>
                            <button class="icon-btn btn-delete-source" data-id="${s.id}" type="button" title="${escapeHtml(t("delete"))}">
                              <span class="material-symbols-outlined">delete</span>
                            </button>
                          </td>
                        </tr>`
                      )
                      .join("")
                  : `<tr><td colspan="4" class="muted">${escapeHtml(t("no_sources"))}</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("models_heading"))}</h2>
        <form id="settings-form" style="display:flex; flex-direction:column; gap:14px;">
          <div class="form-grid">
            <div class="field"><label>${escapeHtml(t("lbl_scout_model"))}</label><input name="scout_model" value="${escapeHtml(settings.scout_model || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_eval_model"))}</label><input name="evaluator_model" value="${escapeHtml(settings.evaluator_model || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_writer_model"))}</label><input name="writer_model" value="${escapeHtml(settings.writer_model || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_applier_model"))}</label><input name="applier_model" value="${escapeHtml(settings.applier_model || "")}" /></div>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("lbl_browser_mode"))}</label>
              <select name="browser_mode">
                <option value="chromium" ${(settings.browser_mode || "chromium") === "chromium" ? "selected" : ""}>${escapeHtml(t("browser_chromium"))}</option>
                <option value="chrome" ${settings.browser_mode === "chrome" ? "selected" : ""}>${escapeHtml(t("browser_chrome"))}</option>
              </select>
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_search_method"))}</label>
              <select name="search_method">
                <option value="browser_ai" ${(settings.search_method || "browser_ai") === "browser_ai" ? "selected" : ""}>${escapeHtml(t("search_browser_ai"))}</option>
                <option value="model_search" ${settings.search_method === "model_search" ? "selected" : ""}>${escapeHtml(t("search_model"))}</option>
                <option value="browser_direct" ${settings.search_method === "browser_direct" ? "selected" : ""}>${escapeHtml(t("search_browser_direct"))}</option>
              </select>
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_ai_mode_model"))}</label>
              <select name="ai_mode_model">
                <option value="4 Neon" ${(settings.ai_mode_model || "4 Neon") === "4 Neon" ? "selected" : ""}>4 Neon</option>
                <option value="4 Hydrogen" ${settings.ai_mode_model === "4 Hydrogen" ? "selected" : ""}>4 Hydrogen</option>
                <option value="4 Carbon" ${settings.ai_mode_model === "4 Carbon" ? "selected" : ""}>4 Carbon</option>
              </select>
            </div>
          </div>

          <h3 class="title-medium" style="margin: 6px 0 0;">${escapeHtml(t("priorities_heading"))}</h3>
          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("prio_freshness"))}</label>
              <input name="freshness_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.freshness_weight ?? 10)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("prio_direct"))}</label>
              <input name="direct_company_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.direct_company_weight ?? 8)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("prio_role"))}</label>
              <input name="role_fit_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.role_fit_weight ?? 7)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("prio_location"))}</label>
              <input name="location_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.location_weight ?? 6)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("prio_language"))}</label>
              <input name="language_fit_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.language_fit_weight ?? 5)}" />
            </div>
          </div>

          <label style="display:flex; align-items:center; gap:10px; font-size:14px;">
            <input type="checkbox" name="avoid_major_aggregators" ${priorities.avoid_major_aggregators !== false ? "checked" : ""} />
            ${escapeHtml(t("prio_avoid_agg"))}
          </label>

          <div class="field">
            <label>${escapeHtml(t("lbl_search_queries"))}</label>
            <textarea name="search_queries">${escapeHtml((settings.search_queries || []).join("\n"))}</textarea>
          </div>

          <label style="display:flex; align-items:center; gap:10px; font-size:14px;">
            <input type="checkbox" name="auto_submit" ${settings.auto_submit ? "checked" : ""} />
            ${escapeHtml(t("lbl_auto_submit"))}
          </label>

          <div class="btn-row">
            <button class="btn btn-filled" type="submit">${escapeHtml(t("btn_save_settings"))}</button>
          </div>
        </form>
      </div>
    </div>
  `;

  document.getElementById("source-add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await apiRequest("/api/sources", {
        method: "POST",
        body: Object.fromEntries(fd.entries()),
      });
      showSnackbar(t("snack_source_added"));
      await renderSettingsView(container);
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-import-examples").addEventListener("click", async () => {
    try {
      await apiRequest("/api/sources/import-examples", { method: "POST" });
      showSnackbar(t("snack_examples_imported"));
      await renderSettingsView(container);
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  container.querySelectorAll(".chk-source-enabled").forEach((chk) => {
    chk.addEventListener("change", async () => {
      await apiRequest(`/api/sources/${chk.dataset.id}`, {
        method: "PATCH",
        body: { enabled: chk.checked },
      });
      showSnackbar(t("snack_source_updated"));
    });
  });

  container.querySelectorAll(".btn-delete-source").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiRequest(`/api/sources/${btn.dataset.id}`, { method: "DELETE" });
      showSnackbar(t("snack_source_deleted"));
      await renderSettingsView(container);
    });
  });

  document.getElementById("settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      scout_model: String(fd.get("scout_model") || "").trim(),
      evaluator_model: String(fd.get("evaluator_model") || "").trim(),
      writer_model: String(fd.get("writer_model") || "").trim(),
      applier_model: String(fd.get("applier_model") || "").trim(),
      browser_mode: String(fd.get("browser_mode") || "chromium"),
      search_method: String(fd.get("search_method") || "browser_ai"),
      ai_mode_model: String(fd.get("ai_mode_model") || "4 Neon"),
      search_priorities: {
        freshness_weight: Number(fd.get("freshness_weight") || 10),
        direct_company_weight: Number(fd.get("direct_company_weight") || 8),
        role_fit_weight: Number(fd.get("role_fit_weight") || 7),
        location_weight: Number(fd.get("location_weight") || 6),
        language_fit_weight: Number(fd.get("language_fit_weight") || 5),
        avoid_major_aggregators: fd.get("avoid_major_aggregators") === "on",
      },
      search_queries: String(fd.get("search_queries") || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean),
      auto_submit: fd.get("auto_submit") === "on",
    };
    try {
      await apiRequest("/api/settings", { method: "PUT", body: { settings: payload } });
      showSnackbar(t("snack_settings_saved"));
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

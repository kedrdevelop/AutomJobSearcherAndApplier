import { apiRequest, showSnackbar } from "../api.js";
import { t } from "../i18n.js";
import { escapeHtml } from "../main.js";

const SEARCH_MODELS = [
  { id: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash-Lite (быстрая, по умолчанию)" },
  { id: "gemini-3.8-flash", label: "Gemini 3.8 Flash (сбалансированная)" },
  { id: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen (умнее)" },
  { id: "gemini-4-neon", label: "Gemini 4 Neon (макс. глубина)" },
];

export async function renderSettingsView(container) {
  const [settingsRes, sourcesRes] = await Promise.all([
    apiRequest("/api/settings"),
    apiRequest("/api/sources"),
  ]);
  const settings = settingsRes.settings || {};
  const apiKeyConfigured = Boolean(settingsRes.api_key_configured);
  const apiKeyMasked = settingsRes.api_key_masked || "";
  const priorities = settings.search_priorities || {};
  const sources = sourcesRes.sources || [];
  const selectedModel = settings.search_model || "gemini-3.5-flash-lite";

  container.innerHTML = `
    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("sources_heading"))}</h2>
        <p class="body-medium muted" style="margin-bottom: 14px;">
          ${escapeHtml(t("sources_desc"))}
        </p>

        <form id="source-add-form" class="form-grid" style="margin-bottom: 16px;">
          <div class="field"><label>${escapeHtml(t("lbl_source_name"))}</label><input name="name" required placeholder="Company Personio / Greenhouse" /></div>
          <div class="field"><label>${escapeHtml(t("lbl_source_url"))}</label><input name="url" type="url" required placeholder="https://company.jobs.personio.de" /></div>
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
          <div class="field">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
              <label>${escapeHtml(t("lbl_api_key"))}</label>
              <span class="status-chip ${apiKeyConfigured ? "status-approved" : "status-needs_manual"}">
                ${
                  apiKeyConfigured
                    ? escapeHtml(t("api_key_set", { masked: apiKeyMasked }))
                    : escapeHtml(t("api_key_missing"))
                }
              </span>
            </div>
            <input name="google_api_key" type="password" autocomplete="off" placeholder="${escapeHtml(t("placeholder_api_key"))}" />
          </div>

          <div class="field">
            <label>${escapeHtml(t("lbl_search_model"))}</label>
            <select name="search_model">
              ${SEARCH_MODELS.map(
                (m) => `<option value="${escapeHtml(m.id)}" ${selectedModel === m.id ? "selected" : ""}>${escapeHtml(m.label)}</option>`
              ).join("")}
            </select>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("lbl_default_max_age"))}</label>
              <input name="max_age_days" type="number" min="1" max="30" value="${escapeHtml(settings.max_age_days ?? 2)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_default_max_jobs"))}</label>
              <input name="max_jobs_default" type="number" min="1" max="50" value="${escapeHtml(settings.max_jobs_default ?? 10)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_search_country"))}</label>
              <input name="search_country" value="${escapeHtml(settings.search_country ?? "Germany")}" placeholder="Germany" />
            </div>
          </div>

          <label style="display:flex; align-items:center; gap:10px; font-size:14px; cursor:pointer;">
            <input type="checkbox" name="only_direct_links" ${settings.only_direct_links ? "checked" : ""} />
            ${escapeHtml(t("chk_only_direct"))}
          </label>

          <h3 class="title-medium" style="margin: 6px 0 0;">${escapeHtml(t("priorities_heading"))}</h3>
          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("prio_direct"))}</label>
              <input name="direct_company_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.direct_company_weight ?? 8)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("prio_role"))}</label>
              <input name="role_fit_weight" type="number" min="1" max="10" value="${escapeHtml(priorities.role_fit_weight ?? 8)}" />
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

          <div class="field">
            <label>${escapeHtml(t("lbl_search_queries"))}</label>
            <textarea name="search_queries" placeholder="Content Creator&#10;Junior Social Media Manager">${escapeHtml((settings.search_queries || []).join("\n"))}</textarea>
          </div>

          <div class="field">
            <label>${escapeHtml(t("lbl_exclude_keywords"))}</label>
            <input name="exclude_keywords" value="${escapeHtml((settings.exclude_keywords || []).join(", "))}" placeholder="Senior, Lead, Principal, Sales" />
          </div>

          <div class="field">
            <label>${escapeHtml(t("lbl_location_aliases"))}</label>
            <textarea name="location_aliases" style="min-height:80px;" placeholder="münchen=munich, muenchen&#10;deutschland=germany">${escapeHtml(
              Object.entries(settings.location_aliases || {})
                .map(([k, vals]) => `${k}=${Array.isArray(vals) ? vals.join(", ") : vals}`)
                .join("\n")
            )}</textarea>
          </div>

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
    const aliasMap = {};
    String(fd.get("location_aliases") || "")
      .split(/\r?\n/)
      .map((ln) => ln.trim())
      .filter(Boolean)
      .forEach((ln) => {
        const idx = ln.indexOf("=");
        if (idx > 0) {
          const key = ln.slice(0, idx).trim().toLowerCase();
          const vals = ln
            .slice(idx + 1)
            .split(",")
            .map((v) => v.trim().toLowerCase())
            .filter(Boolean);
          if (key && vals.length) aliasMap[key] = vals;
        }
      });

    const apiKeyInput = String(fd.get("google_api_key") || "").trim();
    const payload = {
      search_model: String(fd.get("search_model") || "gemini-3.5-flash-lite").trim(),
      max_age_days: Math.min(30, Math.max(1, Number(fd.get("max_age_days") || 2))),
      max_jobs_default: Math.min(50, Math.max(1, Number(fd.get("max_jobs_default") || 10))),
      search_country: String(fd.get("search_country") || "Germany").trim(),
      only_direct_links: fd.get("only_direct_links") === "on",
      exclude_keywords: String(fd.get("exclude_keywords") || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      location_aliases: aliasMap,
      search_priorities: {
        direct_company_weight: Number(fd.get("direct_company_weight") || 8),
        role_fit_weight: Number(fd.get("role_fit_weight") || 8),
        location_weight: Number(fd.get("location_weight") || 6),
        language_fit_weight: Number(fd.get("language_fit_weight") || 5),
      },
      search_queries: String(fd.get("search_queries") || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean),
    };
    if (apiKeyInput) {
      payload.google_api_key = apiKeyInput;
    }
    try {
      await apiRequest("/api/settings", { method: "PUT", body: { settings: payload } });
      showSnackbar(t("snack_settings_saved"));
      await renderSettingsView(container);
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

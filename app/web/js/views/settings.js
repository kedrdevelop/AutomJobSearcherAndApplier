import { apiRequest, showSnackbar } from "../api.js";
import { escapeHtml } from "../main.js";

export async function renderSettingsView(container) {
  const [settingsRes, sourcesRes] = await Promise.all([
    apiRequest("/api/settings"),
    apiRequest("/api/sources"),
  ]);
  const settings = settingsRes.settings || {};
  const sources = sourcesRes.sources || [];

  container.innerHTML = `
    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">Источники вакансий (SQLite)</h2>
        <p class="body-medium muted" style="margin-bottom: 14px;">
          Все карьерные страницы и джоб-борды хранятся в таблице <code>sources</code> базы <code>data/jobs.db</code>.
        </p>

        <form id="source-add-form" class="form-grid" style="margin-bottom: 16px;">
          <div class="field"><label>Название</label><input name="name" required placeholder="Company Careers" /></div>
          <div class="field"><label>URL</label><input name="url" type="url" required placeholder="https://..." /></div>
          <div class="field">
            <label>Тип</label>
            <select name="source_type">
              <option value="career_page">Career Page</option>
              <option value="job_board">Job Board / ATS</option>
            </select>
          </div>
          <div class="btn-row" style="align-items:flex-end;">
            <button class="btn btn-filled" type="submit">Добавить</button>
            <button id="btn-import-examples" class="btn btn-tonal" type="button">Импорт примеров</button>
          </div>
        </form>

        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr><th>Активен</th><th>Источник</th><th>Тип</th><th></th></tr>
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
                            <button class="icon-btn btn-delete-source" data-id="${s.id}" type="button" title="Удалить">
                              <span class="material-symbols-outlined">delete</span>
                            </button>
                          </td>
                        </tr>`
                      )
                      .join("")
                  : '<tr><td colspan="4" class="muted">Источников пока нет.</td></tr>'
              }
            </tbody>
          </table>
        </div>
      </div>

      <div class="md-card">
        <h2 class="title-medium">Модели и параметры подачи</h2>
        <form id="settings-form" style="display:flex; flex-direction:column; gap:14px;">
          <div class="form-grid">
            <div class="field"><label>Scout Model</label><input name="scout_model" value="${escapeHtml(settings.scout_model || "")}" /></div>
            <div class="field"><label>Evaluator Model</label><input name="evaluator_model" value="${escapeHtml(settings.evaluator_model || "")}" /></div>
            <div class="field"><label>Writer Model</label><input name="writer_model" value="${escapeHtml(settings.writer_model || "")}" /></div>
            <div class="field"><label>Applier Model (browser-use)</label><input name="applier_model" value="${escapeHtml(settings.applier_model || "")}" /></div>
          </div>

          <div class="field">
            <label>Поисковые запросы (по одному на строку)</label>
            <textarea name="search_queries">${escapeHtml((settings.search_queries || []).join("\n"))}</textarea>
          </div>

          <label style="display:flex; align-items:center; gap:10px; font-size:14px;">
            <input type="checkbox" name="auto_submit" ${settings.auto_submit ? "checked" : ""} />
            Автоматически нажимать финальную кнопку «Отправить» (по умолчанию выключено)
          </label>

          <div class="btn-row">
            <button class="btn btn-filled" type="submit">Сохранить настройки</button>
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
      showSnackbar("Источник добавлен в SQLite");
      await renderSettingsView(container);
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-import-examples").addEventListener("click", async () => {
    try {
      await apiRequest("/api/sources/import-examples", { method: "POST" });
      showSnackbar("Примеры источников импортированы");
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
      showSnackbar("Статус источника обновлён");
    });
  });

  container.querySelectorAll(".btn-delete-source").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiRequest(`/api/sources/${btn.dataset.id}`, { method: "DELETE" });
      showSnackbar("Источник удалён");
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
      search_queries: String(fd.get("search_queries") || "")
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean),
      auto_submit: fd.get("auto_submit") === "on",
    };
    try {
      await apiRequest("/api/settings", { method: "PUT", body: { settings: payload } });
      showSnackbar("Настройки сохранены");
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

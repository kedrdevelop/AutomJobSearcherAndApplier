import { apiRequest, showSnackbar } from "../api.js";
import { escapeHtml } from "../main.js";

const STATUS_LABELS = {
  new: "Новая",
  evaluated: "Оценена",
  draft_ready: "Письмо готово",
  approved: "Одобрена",
  applied: "Подана",
  needs_manual: "Вручную",
  skipped: "Пропущена",
};

export async function renderJobsView(container) {
  let currentFilter = "";

  async function loadAndDraw() {
    const query = currentFilter ? `?status=${encodeURIComponent(currentFilter)}` : "";
    const data = await apiRequest(`/api/jobs${query}`);
    const jobs = data.jobs || [];

    container.innerHTML = `
      <div class="md-card" style="margin-bottom: 16px;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px;">
          <div class="btn-row">
            <select id="jobs-status-filter" style="height:40px; border-radius:20px; padding:0 14px; border:1px solid var(--md-sys-color-outline); background:var(--md-sys-color-surface-container-highest); color:var(--md-sys-color-on-surface);">
              <option value="">Все статусы (${data.counts?.total ?? 0})</option>
              ${Object.entries(STATUS_LABELS)
                .map(
                  ([key, label]) =>
                    `<option value="${key}" ${currentFilter === key ? "selected" : ""}>${label} (${data.counts?.[key] ?? 0})</option>`
                )
                .join("")}
            </select>
            <button id="btn-add-job-toggle" class="btn btn-tonal" type="button">
              <span class="material-symbols-outlined">add</span>
              Добавить вакансию вручную
            </button>
          </div>
          <a class="btn btn-outlined" href="/api/jobs/export.csv" download="applications.csv">
            <span class="material-symbols-outlined">download</span>
            Скачать CSV
          </a>
        </div>

        <form id="add-job-form" class="form-grid hidden" style="margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--md-sys-color-outline-variant);">
          <div class="field"><label>Название должности *</label><input name="title" required placeholder="Frontend Developer" /></div>
          <div class="field"><label>URL вакансии *</label><input name="url" type="url" required placeholder="https://..." /></div>
          <div class="field"><label>Компания</label><input name="company" placeholder="Company GmbH" /></div>
          <div class="field"><label>Локация</label><input name="location" placeholder="Remote / Hybrid" /></div>
          <div class="btn-row" style="grid-column: 1 / -1;">
            <button class="btn btn-filled" type="submit">Сохранить вакансию</button>
          </div>
        </form>
      </div>

      <div class="md-card">
        <div class="table-wrap">
          <table class="md-table">
            <thead>
              <tr>
                <th>Должность</th>
                <th>Компания</th>
                <th>Score</th>
                <th>Статус</th>
                <th>Действия</th>
              </tr>
            </thead>
            <tbody>
              ${
                jobs.length
                  ? jobs
                      .map(
                        (job) => `<tr>
                          <td>
                            <div style="font-weight:500;">${escapeHtml(job.title)}</div>
                            <a href="${escapeHtml(job.url)}" target="_blank" rel="noopener" class="body-medium muted">Открыть источник</a>
                          </td>
                          <td>${escapeHtml(job.company || "-")}</td>
                          <td>${job.fit_score ?? "-"}</td>
                          <td><span class="status-chip status-${escapeHtml(job.status)}">${escapeHtml(STATUS_LABELS[job.status] || job.status)}</span></td>
                          <td>
                            <div class="btn-row">
                              <button class="btn btn-text btn-open-job" data-id="${job.id}" type="button">Открыть</button>
                            </div>
                          </td>
                        </tr>`
                      )
                      .join("")
                  : '<tr><td colspan="5" class="muted">Вакансий пока нет. Добавьте вручную или запустите поиск.</td></tr>'
              }
            </tbody>
          </table>
        </div>
      </div>
    `;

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
        showSnackbar("Вакансия добавлена");
        await loadAndDraw();
      } catch (err) {
        showSnackbar(err.message);
      }
    });

    container.querySelectorAll(".btn-open-job").forEach((btn) => {
      btn.addEventListener("click", () => openJobDrawer(Number(btn.dataset.id), loadAndDraw));
    });
  }

  await loadAndDraw();
}

async function openJobDrawer(jobId, onUpdated) {
  const [{ job }, profileRes] = await Promise.all([
    apiRequest(`/api/jobs/${jobId}`),
    apiRequest("/api/profile"),
  ]);
  const cvs = profileRes.cvs || [];
  const backdrop = document.getElementById("job-drawer-backdrop");
  document.getElementById("drawer-job-title").textContent = job.title;
  document.getElementById("drawer-job-meta").textContent =
    `${job.company || "Без компании"} | Fit: ${job.fit_score ?? "-"} | Язык: ${job.language || "-"}`;

  const body = document.getElementById("drawer-body");
  body.innerHTML = `
    <div class="form-grid">
      <div class="field">
        <label>Статус</label>
        <select id="drawer-status">
          ${Object.entries(STATUS_LABELS)
            .map(
              ([key, label]) =>
                `<option value="${key}" ${job.status === key ? "selected" : ""}>${label}</option>`
            )
            .join("")}
        </select>
      </div>
      <div class="field">
        <label>Язык вакансии и CL</label>
        <input id="drawer-language" value="${escapeHtml(job.language || "")}" placeholder="de / en" />
      </div>
      <div class="field" style="grid-column: 1 / -1;">
        <label>Выбранное резюме (CV PDF)</label>
        <select id="drawer-selected-cv">
          <option value="">Авто (по умолчанию)</option>
          ${cvs
            .map(
              (cv) =>
                `<option value="${escapeHtml(cv.filename)}" ${job.selected_cv_filename === cv.filename ? "selected" : ""}>${escapeHtml(cv.label || cv.filename)} (${escapeHtml(cv.language)})</option>`
            )
            .join("")}
        </select>
      </div>
    </div>

    <label style="display:flex; align-items:center; gap:10px; font-size:14px;">
      <input type="checkbox" id="drawer-needs-cl" ${job.needs_cover_letter !== false ? "checked" : ""} />
      Для этой вакансии требуется Cover Letter (CL)
    </label>

    <div class="field">
      <label>Короткое сообщение для формы (Nachricht an den Arbeitgeber)</label>
      <textarea id="drawer-short-message" style="min-height:80px;">${escapeHtml(job.short_message || "")}</textarea>
      <div class="btn-row">
        <button id="btn-copy-short" class="btn btn-text" type="button">Копировать текст</button>
      </div>
    </div>

    <div class="field">
      <label>Cover Letter / CL (хранится как текст на языке вакансии; очищено от AI-следов)</label>
      <textarea id="drawer-cover-letter" style="min-height:220px;">${escapeHtml(job.cover_letter_text || "")}</textarea>
      <div class="btn-row">
        <button id="btn-copy-letter" class="btn btn-text" type="button">Копировать CL</button>
        <a class="btn btn-outlined" href="/api/jobs/${job.id}/cover-letter.pdf" target="_blank" rel="noopener">
          <span class="material-symbols-outlined">picture_as_pdf</span>
          Print-to-PDF (временный)
        </a>
      </div>
    </div>

    <div class="field">
      <label>Заметки</label>
      <textarea id="drawer-notes" style="min-height:70px;">${escapeHtml(job.notes || "")}</textarea>
    </div>

    <div class="btn-row" style="justify-content: space-between; margin-top: 8px;">
      <div class="btn-row">
        <button id="btn-save-job" class="btn btn-filled" type="button">Сохранить</button>
        <button id="btn-apply-single" class="btn btn-tonal" type="button">Открыть в browser-use</button>
      </div>
      <button id="btn-delete-job" class="btn btn-text" style="color: var(--md-sys-color-error);" type="button">Удалить</button>
    </div>
  `;

  backdrop.classList.remove("hidden");

  document.getElementById("btn-copy-short").addEventListener("click", async () => {
    await navigator.clipboard.writeText(document.getElementById("drawer-short-message").value);
    showSnackbar("Короткое сообщение скопировано");
  });

  document.getElementById("btn-copy-letter").addEventListener("click", async () => {
    await navigator.clipboard.writeText(document.getElementById("drawer-cover-letter").value);
    showSnackbar("Текст письма скопирован");
  });

  document.getElementById("btn-save-job").addEventListener("click", async () => {
    try {
      await apiRequest(`/api/jobs/${job.id}`, {
        method: "PATCH",
        body: {
          status: document.getElementById("drawer-status").value,
          language: document.getElementById("drawer-language").value,
          selected_cv_filename: document.getElementById("drawer-selected-cv").value,
          needs_cover_letter: document.getElementById("drawer-needs-cl").checked,
          short_message: document.getElementById("drawer-short-message").value,
          cover_letter_text: document.getElementById("drawer-cover-letter").value,
          notes: document.getElementById("drawer-notes").value,
        },
      });
      showSnackbar("Изменения сохранены (текст очищен)");
      await onUpdated();
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-apply-single").addEventListener("click", async () => {
    try {
      await apiRequest("/api/pipeline/apply", { method: "POST", body: { job_ids: [job.id] } });
      showSnackbar("Запущен browser-use для этой вакансии");
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("btn-delete-job").addEventListener("click", async () => {
    try {
      await apiRequest(`/api/jobs/${job.id}`, { method: "DELETE" });
      backdrop.classList.add("hidden");
      showSnackbar("Вакансия удалена");
      await onUpdated();
    } catch (err) {
      showSnackbar(err.message);
    }
  });
}

import { apiRequest, showSnackbar } from "../api.js";
import { escapeHtml } from "../main.js";

function splitLines(text) {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export async function renderProfileView(container) {
  const data = await apiRequest("/api/profile");
  const profile = data.profile || {};
  const personal = profile.personal || {};
  const targeting = profile.targeting || {};
  const documents = profile.documents || {};
  const cvs = data.cvs || [];

  container.innerHTML = `
    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">Личные данные и предпочтения</h2>
        <form id="profile-form" style="display:flex; flex-direction:column; gap:16px;">
          <div class="form-grid">
            <div class="field"><label>Полное имя</label><input name="full_name" value="${escapeHtml(personal.full_name || "")}" /></div>
            <div class="field"><label>Email</label><input name="email" type="email" value="${escapeHtml(personal.email || "")}" /></div>
            <div class="field"><label>Телефон</label><input name="phone" value="${escapeHtml(personal.phone || "")}" /></div>
            <div class="field"><label>Город / Локация</label><input name="location" value="${escapeHtml(personal.location || "")}" /></div>
            <div class="field"><label>LinkedIn</label><input name="linkedin" value="${escapeHtml(personal.linkedin || "")}" /></div>
            <div class="field"><label>Портфолио / Сайт</label><input name="portfolio" value="${escapeHtml(personal.portfolio || "")}" /></div>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>Целевые роли (по одной на строку)</label>
              <textarea name="roles">${escapeHtml((targeting.roles || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>Целевые локации (по одной на строку)</label>
              <textarea name="locations">${escapeHtml((targeting.locations || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>Навыки (по одному на строку)</label>
              <textarea name="skills">${escapeHtml((profile.skills || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>Ограничения do_not_invent (по одному на строку)</label>
              <textarea name="do_not_invent">${escapeHtml((profile.do_not_invent || []).join("\n"))}</textarea>
            </div>
          </div>

          <div class="field">
            <label>Краткое саммари опыта</label>
            <textarea name="summary">${escapeHtml(profile.summary || "")}</textarea>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>Языки резюме/писем (через запятую)</label>
              <input name="languages" value="${escapeHtml((targeting.languages || []).join(", "))}" />
            </div>
            <div class="field">
              <label>Минимальный Fit Score (0-100)</label>
              <input name="min_fit_score" type="number" min="0" max="100" value="${escapeHtml(targeting.min_fit_score ?? 70)}" />
            </div>
            <div class="field">
              <label>Акцентный цвет временного PDF</label>
              <input name="accent_color" type="color" value="${escapeHtml(documents.accent_color || "#B55239")}" style="height:42px; padding:4px;" />
            </div>
          </div>

          <div class="btn-row">
            <button class="btn btn-filled" type="submit">Сохранить профиль</button>
          </div>
        </form>
      </div>

      <div class="md-card">
        <h2 class="title-medium">Резюме (CV PDF)</h2>
        <p class="body-medium muted" style="margin-bottom: 16px;">
          Загрузите одно или несколько готовых PDF-резюме (например, под разные роли или языки). Агент не переписывает резюме, а автоматически выбирает наиболее подходящий файл под каждую вакансию.
        </p>

        <form id="cv-upload-form" class="btn-row" style="margin-bottom: 20px;">
          <input id="cv-file-input" type="file" accept=".pdf,application/pdf" required />
          <button class="btn btn-tonal" type="submit">
            <span class="material-symbols-outlined">upload_file</span>
            Загрузить CV
          </button>
        </form>

        <div id="cv-list">
          ${
            cvs.length
              ? cvs
                  .map(
                    (cv, idx) => `
                      <div class="md-card-tonal" style="margin-bottom:12px;">
                        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                          <div>
                            <div style="font-weight:500;">${escapeHtml(cv.filename)} ${idx === 0 ? '<span class="status-chip status-approved">По умолчанию</span>' : ""}</div>
                            <div class="body-medium muted">${Math.round(cv.size_bytes / 1024)} KB</div>
                          </div>
                          <button class="icon-btn btn-delete-cv" data-name="${escapeHtml(cv.filename)}" type="button" title="Удалить">
                            <span class="material-symbols-outlined">delete</span>
                          </button>
                        </div>
                        <form class="cv-meta-form form-grid" data-name="${escapeHtml(cv.filename)}">
                          <div class="field">
                            <label>Метка / Название</label>
                            <input name="label" value="${escapeHtml(cv.label || "")}" placeholder="Design DE" />
                          </div>
                          <div class="field">
                            <label>Язык CV</label>
                            <select name="language">
                              <option value="any" ${cv.language === "any" ? "selected" : ""}>Любой</option>
                              <option value="de" ${cv.language === "de" ? "selected" : ""}>DE (Немецкий)</option>
                              <option value="en" ${cv.language === "en" ? "selected" : ""}>EN (Английский)</option>
                              <option value="ru" ${cv.language === "ru" ? "selected" : ""}>RU (Русский)</option>
                            </select>
                          </div>
                          <div class="field" style="grid-column: 1 / -1;">
                            <label>Целевые роли для этого CV (через запятую)</label>
                            <input name="target_roles" value="${escapeHtml((cv.target_roles || []).join(", "))}" placeholder="Content Creator, Social Media Manager" />
                          </div>
                          <div class="btn-row">
                            <button class="btn btn-outlined" type="submit">Сохранить теги CV</button>
                          </div>
                        </form>
                      </div>
                    `
                  )
                  .join("")
              : '<p class="body-medium muted">Резюме ещё не загружено.</p>'
          }
        </div>
      </div>
    </div>
  `;

  document.getElementById("profile-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const updatedProfile = {
      ...profile,
      personal: {
        ...personal,
        full_name: fd.get("full_name") || "",
        email: fd.get("email") || "",
        phone: fd.get("phone") || "",
        location: fd.get("location") || "",
        linkedin: fd.get("linkedin") || "",
        portfolio: fd.get("portfolio") || "",
      },
      targeting: {
        ...targeting,
        roles: splitLines(String(fd.get("roles") || "")),
        locations: splitLines(String(fd.get("locations") || "")),
        languages: String(fd.get("languages") || "")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        min_fit_score: Number(fd.get("min_fit_score") || 70),
      },
      summary: String(fd.get("summary") || ""),
      skills: splitLines(String(fd.get("skills") || "")),
      do_not_invent: splitLines(String(fd.get("do_not_invent") || "")),
      documents: {
        ...documents,
        accent_color: String(fd.get("accent_color") || "#B55239"),
      },
    };

    try {
      await apiRequest("/api/profile", { method: "PUT", body: { profile: updatedProfile } });
      showSnackbar("Профиль сохранён в data/profile.yaml");
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  document.getElementById("cv-upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("cv-file-input");
    if (!input.files?.length) return;
    const formData = new FormData();
    formData.append("file", input.files[0]);
    try {
      await apiRequest("/api/profile/cv", { method: "POST", body: formData });
      showSnackbar("Резюме загружено");
      await renderProfileView(container);
    } catch (err) {
      showSnackbar(err.message);
    }
  });

  container.querySelectorAll(".cv-meta-form").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      const roles = String(fd.get("target_roles") || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      try {
        await apiRequest(`/api/profile/cv/${encodeURIComponent(form.dataset.name)}`, {
          method: "PATCH",
          body: {
            label: String(fd.get("label") || "").trim(),
            language: String(fd.get("language") || "any"),
            target_roles: roles,
          },
        });
        showSnackbar("Метаданные CV обновлены");
      } catch (err) {
        showSnackbar(err.message);
      }
    });
  });

  container.querySelectorAll(".btn-delete-cv").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await apiRequest(`/api/profile/cv/${encodeURIComponent(btn.dataset.name)}`, {
          method: "DELETE",
        });
        showSnackbar("Файл резюме удалён");
        await renderProfileView(container);
      } catch (err) {
        showSnackbar(err.message);
      }
    });
  });
}

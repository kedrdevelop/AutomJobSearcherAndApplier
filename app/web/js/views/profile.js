import { apiRequest, showSnackbar } from "../api.js";
import { t } from "../i18n.js";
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
  const appDetails = profile.application_details || {};
  const documents = profile.documents || {};
  const cvs = data.cvs || [];

  container.innerHTML = `
    <div class="grid-2">
      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("profile_heading"))}</h2>
        <form id="profile-form" style="display:flex; flex-direction:column; gap:16px;">
          <div class="form-grid">
            <div class="field"><label>${escapeHtml(t("lbl_full_name"))}</label><input name="full_name" value="${escapeHtml(personal.full_name || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_email"))}</label><input name="email" type="email" value="${escapeHtml(personal.email || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_phone"))}</label><input name="phone" value="${escapeHtml(personal.phone || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_city"))}</label><input name="location" value="${escapeHtml(personal.location || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_linkedin"))}</label><input name="linkedin" value="${escapeHtml(personal.linkedin || "")}" /></div>
            <div class="field"><label>${escapeHtml(t("lbl_portfolio"))}</label><input name="portfolio" value="${escapeHtml(personal.portfolio || "")}" /></div>
          </div>

          <h3 class="title-medium" style="margin: 8px 0 0;">${escapeHtml(t("app_details_heading"))}</h3>
          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("lbl_employment_type"))}</label>
              <input name="employment_type" value="${escapeHtml(appDetails.employment_type || targeting.employment_type || "")}" placeholder="Vollzeit" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_start_date"))}</label>
              <input name="earliest_start_date" value="${escapeHtml(appDetails.earliest_start_date || "")}" placeholder="01.01.2027" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_salary_monthly"))}</label>
              <input name="salary_expectation_monthly_eur" value="${escapeHtml(appDetails.salary_expectation_monthly_eur || "")}" placeholder="2400 - 3000 EUR brutto / Monat" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_salary_annual"))}</label>
              <input name="salary_expectation_annual_eur" value="${escapeHtml(appDetails.salary_expectation_annual_eur || "")}" placeholder="28800 - 36000 EUR brutto / Jahr" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_work_permit"))}</label>
              <input name="work_permit_germany" value="${escapeHtml(appDetails.work_permit_germany || "")}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_drivers_license"))}</label>
              <input name="drivers_license" value="${escapeHtml(appDetails.drivers_license || "")}" />
            </div>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("lbl_target_roles"))}</label>
              <textarea name="roles">${escapeHtml((targeting.roles || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_target_locations"))}</label>
              <textarea name="locations">${escapeHtml((targeting.locations || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_skills"))}</label>
              <textarea name="skills">${escapeHtml((profile.skills || []).join("\n"))}</textarea>
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_languages_spoken"))}</label>
              <textarea name="languages_spoken">${escapeHtml((profile.languages_spoken || []).join("\n"))}</textarea>
            </div>
          </div>

          <div class="field">
            <label>${escapeHtml(t("lbl_do_not_invent"))}</label>
            <textarea name="do_not_invent">${escapeHtml((profile.do_not_invent || []).join("\n"))}</textarea>
          </div>

          <div class="field">
            <label>${escapeHtml(t("lbl_summary"))}</label>
            <textarea name="summary">${escapeHtml(profile.summary || "")}</textarea>
          </div>

          <div class="form-grid">
            <div class="field">
              <label>${escapeHtml(t("lbl_target_langs"))}</label>
              <input name="languages" value="${escapeHtml((targeting.languages || []).join(", "))}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_min_fit"))}</label>
              <input name="min_fit_score" type="number" min="0" max="100" value="${escapeHtml(targeting.min_fit_score ?? 70)}" />
            </div>
            <div class="field">
              <label>${escapeHtml(t("lbl_pdf_accent"))}</label>
              <input name="accent_color" type="color" value="${escapeHtml(documents.accent_color || "#B55239")}" style="height:42px; padding:4px;" />
            </div>
          </div>

          <div class="btn-row">
            <button class="btn btn-filled" type="submit">${escapeHtml(t("btn_save_profile"))}</button>
          </div>
        </form>
      </div>

      <div class="md-card">
        <h2 class="title-medium">${escapeHtml(t("cv_heading"))}</h2>
        <p class="body-medium muted" style="margin-bottom: 16px;">
          ${escapeHtml(t("cv_desc"))}
        </p>

        <form id="cv-upload-form" class="btn-row" style="margin-bottom: 20px;">
          <input id="cv-file-input" type="file" accept=".pdf,application/pdf" required />
          <button class="btn btn-tonal" type="submit">
            <span class="material-symbols-outlined">upload_file</span>
            ${escapeHtml(t("btn_upload_cv"))}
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
                            <div style="font-weight:500;">${escapeHtml(cv.filename)} ${idx === 0 ? `<span class="status-chip status-approved">${escapeHtml(t("cv_default_badge"))}</span>` : ""}</div>
                            <div class="body-medium muted">${Math.round(cv.size_bytes / 1024)} KB</div>
                          </div>
                          <button class="icon-btn btn-delete-cv" data-name="${escapeHtml(cv.filename)}" type="button" title="${escapeHtml(t("delete"))}">
                            <span class="material-symbols-outlined">delete</span>
                          </button>
                        </div>
                        <form class="cv-meta-form form-grid" data-name="${escapeHtml(cv.filename)}">
                          <div class="field">
                            <label>${escapeHtml(t("lbl_cv_label"))}</label>
                            <input name="label" value="${escapeHtml(cv.label || "")}" placeholder="Design DE" />
                          </div>
                          <div class="field">
                            <label>${escapeHtml(t("lbl_cv_lang"))}</label>
                            <select name="language">
                              <option value="any" ${cv.language === "any" ? "selected" : ""}>${escapeHtml(t("lang_any"))}</option>
                              <option value="de" ${cv.language === "de" ? "selected" : ""}>${escapeHtml(t("lang_de"))}</option>
                              <option value="en" ${cv.language === "en" ? "selected" : ""}>${escapeHtml(t("lang_en"))}</option>
                              <option value="ru" ${cv.language === "ru" ? "selected" : ""}>${escapeHtml(t("lang_ru"))}</option>
                            </select>
                          </div>
                          <div class="field" style="grid-column: 1 / -1;">
                            <label>${escapeHtml(t("lbl_cv_roles"))}</label>
                            <input name="target_roles" value="${escapeHtml((cv.target_roles || []).join(", "))}" placeholder="Content Creator, Social Media Manager" />
                          </div>
                          <div class="btn-row">
                            <button class="btn btn-outlined" type="submit">${escapeHtml(t("btn_save_cv_tags"))}</button>
                          </div>
                        </form>
                      </div>
                    `
                  )
                  .join("")
              : `<p class="body-medium muted">${escapeHtml(t("no_cvs"))}</p>`
          }
        </div>
      </div>
    </div>
  `;

  document.getElementById("profile-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const employmentType = String(fd.get("employment_type") || "").trim();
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
        employment_type: employmentType,
        min_fit_score: Number(fd.get("min_fit_score") || 70),
      },
      application_details: {
        ...appDetails,
        employment_type: employmentType,
        salary_expectation_monthly_eur: String(fd.get("salary_expectation_monthly_eur") || "").trim(),
        salary_expectation_annual_eur: String(fd.get("salary_expectation_annual_eur") || "").trim(),
        earliest_start_date: String(fd.get("earliest_start_date") || "").trim(),
        work_permit_germany: String(fd.get("work_permit_germany") || "").trim(),
        drivers_license: String(fd.get("drivers_license") || "").trim(),
      },
      summary: String(fd.get("summary") || ""),
      skills: splitLines(String(fd.get("skills") || "")),
      languages_spoken: splitLines(String(fd.get("languages_spoken") || "")),
      do_not_invent: splitLines(String(fd.get("do_not_invent") || "")),
      documents: {
        ...documents,
        accent_color: String(fd.get("accent_color") || "#B55239"),
      },
    };

    try {
      await apiRequest("/api/profile", { method: "PUT", body: { profile: updatedProfile } });
      showSnackbar(t("snack_profile_saved"));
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
      showSnackbar(t("snack_cv_uploaded"));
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
        showSnackbar(t("snack_cv_tags"));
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
        showSnackbar(t("snack_cv_deleted"));
        await renderProfileView(container);
      } catch (err) {
        showSnackbar(err.message);
      }
    });
  });
}

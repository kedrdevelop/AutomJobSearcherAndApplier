import { subscribePipelineEvents, showSnackbar } from "./api.js";
import { getLang, setLang, t } from "./i18n.js";
import { renderDashboardView } from "./views/dashboard.js";
import { renderJobsView } from "./views/jobs.js";
import { renderProfileView } from "./views/profile.js";
import { renderSettingsView } from "./views/settings.js";

const VIEWS = {
  dashboard: {
    titleKey: "view_dashboard_title",
    subtitleKey: "view_dashboard_subtitle",
    navKey: "nav_dashboard",
    render: renderDashboardView,
  },
  jobs: {
    titleKey: "view_jobs_title",
    subtitleKey: "view_jobs_subtitle",
    navKey: "nav_jobs",
    render: renderJobsView,
  },
  profile: {
    titleKey: "view_profile_title",
    subtitleKey: "view_profile_subtitle",
    navKey: "nav_profile",
    render: renderProfileView,
  },
  settings: {
    titleKey: "view_settings_title",
    subtitleKey: "view_settings_subtitle",
    navKey: "nav_settings",
    render: renderSettingsView,
  },
};

const state = {
  currentView: "dashboard",
  logs: [],
  runnerStatus: "idle",
};

export function appendLog(entry) {
  const stamp = entry.timestamp ? entry.timestamp.slice(11, 19) : new Date().toTimeString().slice(0, 8);
  state.logs.unshift(`[${stamp}] ${entry.message || entry.type}`);
  if (state.logs.length > 80) state.logs.pop();
  const logBox = document.getElementById("activity-log");
  if (logBox) {
    logBox.innerHTML = state.logs
      .map((line) => `<div class="log-line">${escapeHtml(line)}</div>`)
      .join("");
  }
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function applyShellTranslations() {
  const lang = getLang();
  document.documentElement.lang = lang;
  document.title = t("app_title");

  document.querySelectorAll(".rail-item").forEach((btn) => {
    const view = VIEWS[btn.dataset.view];
    const lbl = btn.querySelector(".rail-label");
    if (view && lbl) lbl.textContent = t(view.navKey);
  });

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.lang === lang);
  });

  const activeView = VIEWS[state.currentView] || VIEWS.dashboard;
  document.getElementById("view-title").textContent = t(activeView.titleKey);
  document.getElementById("view-subtitle").textContent = t(activeView.subtitleKey);
  document.getElementById("drawer-close-btn").title = t("close");

  const chip = document.getElementById("runner-chip");
  if (state.runnerStatus === "idle") {
    chip.textContent = t("status_ready");
  } else if (state.runnerStatus === "error") {
    chip.textContent = t("status_error");
  }
}

async function switchView(viewName) {
  const view = VIEWS[viewName] || VIEWS.dashboard;
  state.currentView = viewName;

  document.querySelectorAll(".rail-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  applyShellTranslations();

  const container = document.getElementById("view-container");
  container.innerHTML = `<div class="md-card"><p class="body-medium muted">${escapeHtml(t("loading"))}</p></div>`;
  try {
    await view.render(container, { state, switchView, appendLog });
  } catch (err) {
    container.innerHTML = `<div class="md-card"><p class="body-medium">${escapeHtml(t("error_prefix"))}${escapeHtml(err.message)}</p></div>`;
    showSnackbar(err.message);
  }
}

function setupDrawer() {
  const backdrop = document.getElementById("job-drawer-backdrop");
  const closeBtn = document.getElementById("drawer-close-btn");
  closeBtn.addEventListener("click", () => backdrop.classList.add("hidden"));
  backdrop.addEventListener("click", (e) => {
    if (e.target === backdrop) backdrop.classList.add("hidden");
  });
}

function setupLanguageSwitch() {
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".lang-btn");
    if (!btn) return;
    setLang(btn.dataset.lang);
    applyShellTranslations();
    switchView(state.currentView);
  });
}

function init() {
  document.querySelectorAll(".rail-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  setupDrawer();
  setupLanguageSwitch();
  applyShellTranslations();

  subscribePipelineEvents((evt) => {
    const chip = document.getElementById("runner-chip");
    if (evt.type === "started" || evt.type === "progress") {
      state.runnerStatus = "running";
      chip.textContent = evt.message || t("status_running");
      chip.className = "status-chip status-running";
    } else if (evt.type === "completed" || evt.type === "error") {
      state.runnerStatus = evt.type === "completed" ? "idle" : "error";
      chip.textContent = evt.type === "completed" ? t("status_ready") : t("status_error");
      chip.className = "status-chip";
      if (state.currentView === "dashboard" || state.currentView === "jobs") {
        switchView(state.currentView);
      }
    }
    if (evt.message) appendLog(evt);
  });

  switchView("dashboard");
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}

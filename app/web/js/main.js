import { subscribePipelineEvents, showSnackbar } from "./api.js";
import { renderDashboardView } from "./views/dashboard.js";
import { renderJobsView } from "./views/jobs.js";
import { renderProfileView } from "./views/profile.js";
import { renderSettingsView } from "./views/settings.js";

const VIEWS = {
  dashboard: {
    title: "Дашборд",
    subtitle: "Статус пайплайна, быстрый запуск и журнал событий",
    render: renderDashboardView,
  },
  jobs: {
    title: "Вакансии",
    subtitle: "Оценка релевантности, текстовые письма и подача через browser-use",
    render: renderJobsView,
  },
  profile: {
    title: "Профиль и CV",
    subtitle: "Личные данные, целевые роли, ограничения и загрузка резюме (PDF)",
    render: renderProfileView,
  },
  settings: {
    title: "Настройки",
    subtitle: "Источники вакансий в SQLite, модели Gemini и режим автоотправки",
    render: renderSettingsView,
  },
};

const state = {
  currentView: "dashboard",
  logs: [],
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

async function switchView(viewName) {
  const view = VIEWS[viewName] || VIEWS.dashboard;
  state.currentView = viewName;

  document.querySelectorAll(".rail-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  document.getElementById("view-title").textContent = view.title;
  document.getElementById("view-subtitle").textContent = view.subtitle;

  const container = document.getElementById("view-container");
  container.innerHTML = '<div class="md-card"><p class="body-medium muted">Загрузка...</p></div>';
  try {
    await view.render(container, { state, switchView, appendLog });
  } catch (err) {
    container.innerHTML = `<div class="md-card"><p class="body-medium">Ошибка: ${escapeHtml(err.message)}</p></div>`;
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

function init() {
  document.querySelectorAll(".rail-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  setupDrawer();

  subscribePipelineEvents((evt) => {
    const chip = document.getElementById("runner-chip");
    if (evt.type === "started" || evt.type === "progress") {
      chip.textContent = evt.message || "Выполняется...";
      chip.className = "status-chip status-running";
    } else if (evt.type === "completed" || evt.type === "error") {
      chip.textContent = evt.type === "completed" ? "Готов к работе" : "Ошибка задачи";
      chip.className = "status-chip";
      if (state.currentView === "dashboard" || state.currentView === "jobs") {
        switchView(state.currentView);
      }
    }
    if (evt.message) appendLog(evt);
  });

  switchView("dashboard");
}

document.addEventListener("DOMContentLoaded", init);

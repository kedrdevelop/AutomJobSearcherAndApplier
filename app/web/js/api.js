/** Shared REST API client and adaptive status polling for AutomJobSearcher UI. */

export async function apiRequest(url, options = {}) {
  const config = { ...options };
  if (config.body && !(config.body instanceof FormData) && typeof config.body !== "string") {
    config.headers = {
      "Content-Type": "application/json",
      ...(config.headers || {}),
    };
    config.body = JSON.stringify(config.body);
  }

  const response = await fetch(url, config);
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    const detail = typeof data === "object" && data?.detail ? data.detail : String(data);
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return data;
}

export function showSnackbar(message) {
  const el = document.getElementById("snackbar");
  if (!el) return;
  el.textContent = message;
  el.classList.remove("hidden");
  clearTimeout(window.__snackbarTimer);
  window.__snackbarTimer = setTimeout(() => el.classList.add("hidden"), 3200);
}

/**
 * Poll `/api/pipeline/status?since_seq=...` so there are no long-lived open HTTP
 * connections that block Uvicorn hot-reload or Ctrl+C shutdown on Windows.
 */
export function subscribePipelineEvents(onEvent) {
  let stopped = false;
  let lastSeq = 0;
  let timerId = null;

  async function poll() {
    if (stopped) return;
    let nextDelay = 5000;
    try {
      const data = await apiRequest(`/api/pipeline/status?since_seq=${lastSeq}`);
      const events = data.events || [];
      for (const evt of events) {
        if (typeof evt.seq === "number" && evt.seq > lastSeq) {
          lastSeq = evt.seq;
        }
        onEvent(evt);
      }
      if (data.runner?.running) {
        nextDelay = 1200;
      }
    } catch {
      nextDelay = 6000;
    }
    if (!stopped) {
      timerId = setTimeout(poll, nextDelay);
    }
  }

  poll();
  return {
    close() {
      stopped = true;
      if (timerId) clearTimeout(timerId);
    },
  };
}

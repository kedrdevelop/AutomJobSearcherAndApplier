/** Shared REST API client and SSE subscriber for AutomJobSearcher UI. */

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

export function subscribePipelineEvents(onEvent) {
  const source = new EventSource("/api/pipeline/events");
  source.onmessage = (event) => {
    try {
      const parsed = JSON.parse(event.data);
      onEvent(parsed);
    } catch {
      // Ignore keepalive or malformed frames
    }
  };
  return source;
}

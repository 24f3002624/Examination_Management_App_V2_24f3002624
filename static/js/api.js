const { reactive } = window.Vue;

const TOKEN_KEY = "emp_v2_token";
const USER_KEY = "emp_v2_user";

function readStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export const store = reactive({
  token: localStorage.getItem(TOKEN_KEY) || "",
  user: readStoredUser(),
  alerts: [],
  authReady: false,
});

let nextAlertId = 1;

export function notify(message, type = "info", timeoutMs = 5000) {
  const id = nextAlertId++;
  store.alerts.push({ id, message, type });
  if (timeoutMs > 0) {
    setTimeout(() => dismissAlert(id), timeoutMs);
  }
}

export function dismissAlert(id) {
  const index = store.alerts.findIndex((item) => item.id === id);
  if (index !== -1) {
    store.alerts.splice(index, 1);
  }
}

export function setSession(token, user) {
  store.token = token || "";
  store.user = user || null;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);

  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  else localStorage.removeItem(USER_KEY);
}

export function updateStoredUser(user) {
  store.user = user || null;
  if (user) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
}

export function clearSession() {
  setSession("", null);
}

export function homeRouteForRole(role) {
  if (role === "Admin") return "/admin";
  if (role === "Examiner") return "/examiner";
  if (role === "Student") return "/student";
  return "/";
}

const STATUS_BADGES = {
  Active: "text-bg-success",
  Available: "text-bg-success",
  "Booking Open": "text-bg-success",
  Completed: "text-bg-success",
  Published: "text-bg-success",
  Sent: "text-bg-success",
  Booked: "text-bg-primary",
  "Slot Creation": "text-bg-warning",
  Processing: "text-bg-warning",
  Pending: "text-bg-warning",
  Queued: "text-bg-warning",
  Logged: "text-bg-info",
  Failed: "text-bg-danger",
  Cancelled: "text-bg-secondary",
  Closed: "text-bg-secondary",
  Inactive: "text-bg-secondary",
  Full: "text-bg-dark",
};

export function statusBadge(status) {
  return STATUS_BADGES[status] || "text-bg-light border text-dark";
}

export async function runWithFlag(component, flagName, taskFn) {
  component[flagName] = true;
  try {
    return await taskFn();
  } catch (err) {
    notify(err.message, "danger");
  } finally {
    component[flagName] = false;
  }
}

function buildHeaders(extraHeaders = {}, sendJson = false) {
  const headers = { ...extraHeaders };
  if (sendJson && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  if (store.token) {
    headers["Authorization"] = `Bearer ${store.token}`;
  }
  return headers;
}

export async function apiFetch(path, options = {}) {
  const method = options.method || "GET";
  const body = options.body;
  const extraHeaders = options.headers || {};
  const sendJson = body !== undefined && !(body instanceof FormData);

  const response = await fetch(path, {
    method,
    headers: buildHeaders(extraHeaders, sendJson),
    body: body === undefined ? undefined : (sendJson ? JSON.stringify(body) : body),
  });

  const text = await response.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { raw: text };
    }
  }

  if (!response.ok) {
    if (response.status === 401 && path !== "/api/auth/login") {
      clearSession();
    }
    const errorMsg = data.error || data.message || `Request failed (${response.status})`;
    const error = new Error(errorMsg);
    error.status = response.status;
    throw error;
  }

  return data;
}

export async function downloadBlob(path, fallbackFilename) {
  const response = await fetch(path, { method: "GET", headers: buildHeaders() });
  if (!response.ok) {
    throw new Error(`Download failed (${response.status})`);
  }

  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(disposition);

  const fileUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = fileUrl;
  link.download = match ? decodeURIComponent(match[1]) : fallbackFilename;
  document.body.appendChild(link);
  link.click();
  link.remove();

  setTimeout(() => URL.revokeObjectURL(fileUrl), 1000);
}

export async function fetchTextWithAuth(path) {
  const response = await fetch(path, { method: "GET", headers: buildHeaders() });
  if (!response.ok) {
    throw new Error(`Preview failed (${response.status})`);
  }
  return response.text();
}

export async function restoreSession() {
  if (!store.token) {
    store.authReady = true;
    return null;
  }

  try {
    const data = await apiFetch("/api/auth/me");
    updateStoredUser(data.user);
    store.authReady = true;
    return data.user;
  } catch {
    clearSession();
    store.authReady = true;
    return null;
  }
}

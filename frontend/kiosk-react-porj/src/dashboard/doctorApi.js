// Versioned dashboard API client. VITE_API_BASE_URL is the backend origin
// (e.g. http://localhost:8000); every request is prefixed with /api/v1.
// If the env value already includes an /api/v1 suffix it is not doubled.
const RAW_API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
export const API_BASE = /\/api\/v1$/.test(RAW_API_BASE) ? RAW_API_BASE : `${RAW_API_BASE}/api/v1`;

const TOKEN_KEY = 'doctor_token';
const REFRESH_TOKEN_KEY = 'doctor_refresh_token';
const NO_REFRESH_PATHS = ['/auth/login', '/auth/refresh'];
const memoryStore = new Map();

function readStore(storage, key) {
  try {
    return storage.getItem(key);
  } catch {
    return null;
  }
}

function writeStore(storage, key, value) {
  storage.setItem(key, value);
}

function removeStore(storage, key) {
  try {
    storage.removeItem(key);
  } catch {
    // Ignore storage access errors in private or blocked contexts.
  }
}

function getStoredValue(key) {
  return (
    readStore(localStorage, key) ||
    readStore(sessionStorage, key) ||
    memoryStore.get(key) ||
    null
  );
}

function storeValue(key, value) {
  try {
    writeStore(localStorage, key, value);
    removeStore(sessionStorage, key);
    memoryStore.delete(key);
    return;
  } catch {
    // localhost:5173 localStorage is shared with other apps and can be full.
  }

  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
    writeStore(localStorage, key, value);
    removeStore(sessionStorage, key);
    memoryStore.delete(key);
    return;
  } catch {
    // Still full or unavailable.
  }

  try {
    writeStore(sessionStorage, key, value);
    memoryStore.set(key, value);
    return;
  } catch {
    memoryStore.set(key, value);
  }
}

function clearStoredValue(key) {
  removeStore(localStorage, key);
  removeStore(sessionStorage, key);
  memoryStore.delete(key);
}

export const getStoredToken = () => getStoredValue(TOKEN_KEY);
export const storeToken = (token) => storeValue(TOKEN_KEY, token);
export const clearToken = () => clearStoredValue(TOKEN_KEY);

export const getStoredRefreshToken = () => getStoredValue(REFRESH_TOKEN_KEY);
export const storeRefreshToken = (token) => storeValue(REFRESH_TOKEN_KEY, token);
export const clearRefreshToken = () => clearStoredValue(REFRESH_TOKEN_KEY);

export const storeTokens = ({ access_token, refresh_token } = {}) => {
  if (access_token) storeToken(access_token);
  if (refresh_token) storeRefreshToken(refresh_token);
};

export const clearTokens = () => {
  clearToken();
  clearRefreshToken();
};

export async function logoutRequest(refreshToken) {
  try {
    await fetch(`${API_BASE}/auth/logout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken || null }),
    });
  } catch {
    // Local session is cleared by the caller even if the network request fails.
  }
}

let onUnauthorized = null;
export const setUnauthorizedHandler = (fn) => {
  onUnauthorized = fn;
};

// Single in-flight refresh shared by concurrent 401s, so a burst of
// requests only triggers one /auth/refresh call.
let refreshPromise = null;

export function refreshAccessToken() {
  if (refreshPromise) return refreshPromise;
  const refreshToken = getStoredRefreshToken();
  if (!refreshToken) return Promise.resolve(null);

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      if (!res.ok) return null;
      const data = await res.json().catch(() => null);
      if (!data?.access_token) return null;
      storeTokens(data);
      return data.access_token;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

function normalizePath(path) {
  return path.startsWith('/') ? path : `/${path}`;
}

function buildHeaders(body, auth, token) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

async function parseResponse(res) {
  let data = null;
  try {
    data = await res.json();
  } catch {
    // response had no JSON body
  }
  return data;
}

function parseError(res, data) {
  let message = 'Request failed';
  if (typeof data?.detail === 'string') message = data.detail;
  else if (Array.isArray(data?.detail)) message = 'Please check the values you entered';
  const error = new Error(message);
  error.status = res.status;
  return error;
}

export async function apiFetch(path, { method = 'GET', body, auth = true, _retried = false } = {}) {
  const url = `${API_BASE}${normalizePath(path)}`;
  const res = await fetch(url, {
    method,
    headers: buildHeaders(body, auth, auth ? getStoredToken() : null),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (res.status === 401 && auth) {
    if (!_retried && !NO_REFRESH_PATHS.includes(normalizePath(path)) && getStoredRefreshToken()) {
      const newToken = await refreshAccessToken();
      if (newToken) {
        return apiFetch(path, { method, body, auth, _retried: true });
      }
    }
    clearTokens();
    if (onUnauthorized) onUnauthorized();
  }

  const data = await parseResponse(res);
  if (!res.ok) throw parseError(res, data);
  return data;
}

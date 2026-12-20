// Versioned dashboard API client. VITE_API_BASE_URL is the backend origin
// (e.g. http://localhost:8000); every request is prefixed with /api/v1.
// If the env value already includes an /api/v1 suffix it is not doubled.
const RAW_API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
export const API_BASE = /\/api\/v1$/.test(RAW_API_BASE) ? RAW_API_BASE : `${RAW_API_BASE}/api/v1`;

const TOKEN_KEY = 'doctor_token';
const REFRESH_TOKEN_KEY = 'doctor_refresh_token';
const NO_REFRESH_PATHS = ['/auth/login', '/auth/refresh'];

export const getStoredToken = () => localStorage.getItem(TOKEN_KEY);
export const storeToken = (token) => localStorage.setItem(TOKEN_KEY, token);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

export const getStoredRefreshToken = () => localStorage.getItem(REFRESH_TOKEN_KEY);
export const storeRefreshToken = (token) => localStorage.setItem(REFRESH_TOKEN_KEY, token);
export const clearRefreshToken = () => localStorage.removeItem(REFRESH_TOKEN_KEY);

export const storeTokens = ({ access_token, refresh_token } = {}) => {
  if (access_token) storeToken(access_token);
  if (refresh_token) storeRefreshToken(refresh_token);
};

export const clearTokens = () => {
  clearToken();
  clearRefreshToken();
};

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

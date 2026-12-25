import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  apiFetch,
  clearTokens,
  getStoredRefreshToken,
  getStoredToken,
  logoutRequest,
  setUnauthorizedHandler,
  storeTokens,
} from './doctorApi.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [doctor, setDoctor] = useState(null);
  const [loading, setLoading] = useState(Boolean(getStoredToken()));

  const logout = useCallback(async () => {
    const refreshToken = getStoredRefreshToken();
    clearTokens();
    setDoctor(null);
    if (refreshToken) await logoutRequest(refreshToken);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    if (!getStoredToken()) return;
    apiFetch('/doctor/me')
      .then((data) => {
        if (data) setDoctor(data);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [logout]);

  const login = async (email, password) => {
    const data = await apiFetch('/auth/login', {
      method: 'POST',
      body: { email, password },
      auth: false,
    });
    storeTokens(data);
    setDoctor(data.doctor);
  };

  return (
    <AuthContext.Provider value={{ doctor, setDoctor, loading, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);

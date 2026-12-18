import { useEffect, useState } from 'react';
import { apiFetch } from './doctorApi.js';
import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from './AuthContext.jsx';
import './doctor.css';

export default function DoctorLayout() {
  const { doctor, logout } = useAuth();

  const [alerts, setAlerts] = useState([]);
  const [alertError, setAlertError] = useState(false);

  useEffect(() => {
    let active = true;
    async function refreshAlerts() {
      try {
        const pending = await apiFetch('/doctor/escalations');
        if (active) {
          setAlerts(pending);
          setAlertError(false);
        }
      } catch {
        if (active) setAlertError(true);
      }
    }
    refreshAlerts();
    const timer = window.setInterval(refreshAlerts, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  async function clearAlert(id) {
    try {
      await apiFetch(`/doctor/escalations/${id}/clear`, { method: 'POST' });
      setAlerts((pending) => pending.filter((alert) => alert.id !== id));
    } catch {
      setAlertError(true);
    }
  }

  const linkClass = ({ isActive }) => `dr-nav-link${isActive ? ' dr-nav-link--active' : ''}`;

  return (
    <div className="dr-shell">
      <aside className="dr-sidebar">
        <div className="dr-sidebar-head">
          <p className="dr-sidebar-name">{doctor.name}</p>
          {doctor.department && <p className="dr-sidebar-dept">{doctor.department}</p>}
        </div>

        <nav className="dr-nav">
          <NavLink to="/dr" end className={linkClass}>
            Current tokens
          </NavLink>
          <NavLink to="/dr/history" className={linkClass}>
            History
          </NavLink>
          <NavLink to="/dr/profile" className={linkClass}>
            Profile
          </NavLink>
        </nav>

        <button type="button" className="dr-logout" onClick={logout}>
          Log out
        </button>
      </aside>

      <main className="dr-main">
        {alertError && <p role="status">Staff alerts are temporarily unavailable.</p>}
        {alerts.length > 0 && (
          <section aria-label="Kiosks requesting staff assistance">
            <h2>Staff assistance requested</h2>
            <ul>
              {alerts.map((alert) => (
                <li key={alert.id}>
                  {alert.kiosk_id ? `Kiosk ${alert.kiosk_id}` : 'Kiosk'}{' '}
                  <button type="button" onClick={() => clearAlert(alert.id)}>Clear after assisting</button>
                </li>
              ))}
            </ul>
          </section>
        )}
        <Outlet />
      </main>
    </div>
  );
}
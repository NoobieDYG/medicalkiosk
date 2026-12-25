import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from './AuthContext.jsx';
import { queueTitle, roleLabel } from './roles.js';
import { useDashboardChrome } from './useDashboardChrome.js';
import './doctor.css';

export default function DoctorLayout() {
  const { doctor, logout } = useAuth();
  useDashboardChrome('Staff dashboard');

  const linkClass = ({ isActive }) => `dr-nav-link${isActive ? ' dr-nav-link--active' : ''}`;

  return (
    <div className="dr-shell">
      <aside className="dr-sidebar">
        <div className="dr-brand">
          <p className="dr-brand-kicker">MedKiosk</p>
          <p className="dr-brand-title">Staff dashboard</p>
        </div>

        <div className="dr-sidebar-head">
          <p className="dr-sidebar-name">{doctor.name}</p>
          {doctor.department && <p className="dr-sidebar-dept">{doctor.department}</p>}
          <p className="dr-role-chip">{roleLabel(doctor.role)}</p>
        </div>

        <nav className="dr-nav" aria-label="Staff">
          <NavLink to="/dr" end className={linkClass}>
            {queueTitle(doctor.role)}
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
        <Outlet />
      </main>
    </div>
  );
}

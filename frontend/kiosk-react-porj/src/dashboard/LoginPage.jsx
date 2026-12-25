import { useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from './AuthContext.jsx';
import DashboardSplash from './DashboardSplash.jsx';
import { useDashboardChrome } from './useDashboardChrome.js';
import './doctor.css';

export default function LoginPage() {
  const { doctor, loading, login } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useDashboardChrome('Staff sign in');

  if (loading) {
    return <DashboardSplash message="Checking your session…" />;
  }

  if (doctor) {
    const from = location.state?.from?.pathname || '/dr';
    return <Navigate to={from} replace />;
  }

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="dr-login">
      <div className="dr-login-card">
        <p className="dr-login-kicker">MedKiosk</p>
        <h1 className="dr-login-title">Staff sign in</h1>
        <p className="dr-login-copy">
          Sign in to review the queue, complete visits, and print OPD slips.
        </p>

        <form className="dr-form" onSubmit={handleSubmit}>
          <label className="dr-label" htmlFor="staff-email">
            Email
            <input
              id="staff-email"
              className="dr-input"
              type="email"
              name="email"
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </label>
          <label className="dr-label" htmlFor="staff-password">
            Password
            <input
              id="staff-password"
              className="dr-input"
              type="password"
              name="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error && <p className="dr-error">{error}</p>}
          <button type="submit" className="dr-btn dr-btn--primary dr-btn--block" disabled={submitting}>
            {submitting ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </div>
    </div>
  );
}

import './doctor.css';
import { useDashboardChrome } from './useDashboardChrome.js';

export default function DashboardSplash({ message = 'Loading…' }) {
  useDashboardChrome();

  return (
    <div className="dr-splash">
      <p className="dr-splash-brand">MedKiosk</p>
      <p className="dr-muted">{message}</p>
    </div>
  );
}

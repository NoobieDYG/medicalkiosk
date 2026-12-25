import Mascot from '../../components/Mascot/Mascot.jsx';
import './TokenDisplay.css';

export default function TokenDisplay({ token, onReset }) {
  const details = token && typeof token === 'object' ? token : { token_number: token };
  const number = details.token_number ?? '—';

  return (
    <div className="token-display">
      <div className="token-display__card">
        <Mascot state="idle" />
        <p className="token-display__kicker">You're checked in</p>
        <p className="token-display__label">Your token number</p>
        <p className="token-display__number">{number}</p>
        {(details.doctor_name || details.department) && (
          <dl className="token-display__meta">
            {details.doctor_name && (
              <div>
                <dt>Doctor</dt>
                <dd>{details.doctor_name}</dd>
              </div>
            )}
            {details.department && (
              <div>
                <dt>Department</dt>
                <dd>{details.department}</dd>
              </div>
            )}
          </dl>
        )}
        <p className="token-display__hint">Please take a seat. We'll call your number shortly.</p>

        <button className="token-display__reset-button" onClick={onReset}>
          Done
        </button>
      </div>
    </div>
  );
}

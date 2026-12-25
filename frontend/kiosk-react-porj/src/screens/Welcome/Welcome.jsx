import Mascot from '../../components/Mascot/Mascot.jsx';
import './Welcome.css';

export default function Welcome({ onStart }) {
  return (
    <div className="welcome">
      <div className="welcome__content">
        <p className="welcome__kicker">MedKiosk</p>
        <Mascot state="idle" />
        <h1 className="welcome__headline">Hi, I'm here to help.</h1>
        <p className="welcome__subline">Tap below and tell me what's bothering you today.</p>
        <button className="welcome__start-button" onClick={onStart}>
          Tap to start
        </button>
        <p className="welcome__privacy">
          This kiosk collects intake details and issues a queue token for the clinic. It does not
          diagnose or prescribe.
        </p>
      </div>
    </div>
  );
}

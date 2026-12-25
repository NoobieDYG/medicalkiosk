import { useState } from 'react';
import Mascot from '../../components/Mascot/Mascot.jsx';
import { mascotStatusLabel } from '../../components/Mascot/mascotStates.js';
import Transcript from '../../components/Transcript/Transcript.jsx';
import StageLayout from '../../components/StageLayout/StageLayout.jsx';
import DoctorPanel from '../../components/DoctorPanel/DoctorPanel.jsx';
import { stageLabel } from '../../state/sessionMachine.js';
import './Conversation.css';

export default function Conversation({
  mascotState,
  transcriptLines,
  doctorList,
  selectedDoctor,
  onSelectDoctor,
  micActive,
  onToggleMic,
  onSendText,
  onConfirm,
  stage,
  emergency,
  awaitingConfirmation,
  statusError,
  connected = true,
  onStartOver,
}) {
  const [draft, setDraft] = useState('');
  const inEmergency = Boolean(emergency);

  // panelActive is DERIVED from doctorList presence, per spec — never a
  // separately managed flag, so there's no way for UI and data to drift apart.
  // In an emergency the doctor panel is never shown.
  const panelActive = !inEmergency && Boolean(doctorList && doctorList.length > 0);
  const stageText = stageLabel(stage);
  const statusText = emergency ? 'Staff assistance needed' : mascotStatusLabel(mascotState);
  const reviewDepartment = selectedDoctor?.specialty || selectedDoctor?.department;

  const handleTextSubmit = (event) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || inEmergency) return;
    const sent = onSendText?.(text);
    if (sent !== false) setDraft('');
  };

  if (inEmergency) {
    const actions = emergency.actions || [];
    return (
      <div className="conversation conversation--emergency">
        <div
          className="emergency"
          role="alert"
          aria-live="assertive"
          aria-atomic="true"
        >
          <p className="emergency__badge">Urgent</p>
          <h1 className="emergency__title">{emergency.title}</h1>
          <p className="emergency__message">{emergency.message}</p>

          {actions.length > 0 && (
            <ul className="emergency__actions">
              {actions.map((action, i) => {
                const label = typeof action === 'string' ? action : action.label;
                const href = typeof action === 'object' ? action.href || action.url : null;
                if (!label) return null;
                return (
                  <li key={i} className="emergency__action">
                    {href ? <a href={href}>{label}</a> : label}
                  </li>
                );
              })}
            </ul>
          )}

          <p className="emergency__hint">
            Please stay where you are and speak to a staff member now. If this is an emergency, call
            local emergency services immediately.
          </p>

          {onStartOver && (
            <button type="button" className="emergency__reset-button" onClick={onStartOver}>
              Start over
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="conversation">
      <header className="conversation__top">
        <div>
          <p className="conversation__kicker">MedKiosk</p>
          <p className="conversation__brand">Clinic intake</p>
        </div>
        <div className="conversation__status" role="status" aria-live="polite">
          {stageText && (
            <span className="conversation__stage">
              Step: <strong>{stageText}</strong>
            </span>
          )}
          <span className={`conversation__state conversation__state--${mascotState}`}>
            {statusText}
          </span>
          {!connected && <span className="conversation__disconnected">Connecting…</span>}
        </div>
      </header>

      <StageLayout
        panelActive={panelActive}
        mascotSlot={<Mascot state={mascotState} />}
        transcriptSlot={<Transcript lines={transcriptLines} />}
        panelSlot={<DoctorPanel items={doctorList} onSelect={onSelectDoctor} />}
      />

      {awaitingConfirmation && (
        <section className="conversation__review" aria-live="polite">
          <p className="conversation__review-kicker">Review your booking</p>
          <h2 className="conversation__review-title">
            {selectedDoctor?.name ? `Dr. ${selectedDoctor.name}` : 'Confirm your selected doctor'}
          </h2>
          {reviewDepartment && <p className="conversation__review-meta">{reviewDepartment}</p>}
          <p className="conversation__review-copy">
            A queue token is issued only after you confirm. You can still change the doctor or correct
            any detail before then.
          </p>
        </section>
      )}

      {statusError && (
        <p className="conversation__error" role="alert">
          {statusError}
        </p>
      )}

      <div className="conversation__controls">
        <button
          type="button"
          className={`conversation__mic-button${micActive ? ' conversation__mic-button--active' : ''}`}
          onClick={onToggleMic}
          aria-pressed={micActive}
          aria-label={micActive ? 'Stop listening' : 'Speak your answer'}
        >
          {micActive ? 'Listening… tap to stop' : 'Tap to speak'}
        </button>

        {awaitingConfirmation && (
          <button type="button" className="conversation__confirm-button" onClick={onConfirm}>
            Confirm and get token
          </button>
        )}

        {onStartOver && (
          <button type="button" className="conversation__start-over-button" onClick={onStartOver}>
            Start over
          </button>
        )}
      </div>

      <div className="conversation__text-fallback">
        <form className="conversation__text-form" onSubmit={handleTextSubmit}>
          <label htmlFor="conversation-text-input" className="conversation__text-label">
            Type your answer instead (works if the microphone does not)
          </label>
          <div className="conversation__text-row">
            <input
              id="conversation-text-input"
              className="conversation__text-input"
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Type your answer here…"
              autoComplete="off"
              enterKeyHint="send"
              maxLength={500}
            />
            <button
              type="submit"
              className="conversation__send-button"
              disabled={!draft.trim()}
            >
              Send
            </button>
          </div>
        </form>
        <p className="conversation__hint">
          You can correct any detail by typing or saying it, for example &ldquo;change doctor&rdquo; or
          &ldquo;actually, my pain started yesterday&rdquo;.
        </p>
      </div>
    </div>
  );
}

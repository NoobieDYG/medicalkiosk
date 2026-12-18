import { useState } from 'react';
import Mascot from '../../components/Mascot/Mascot.jsx';
import Transcript from '../../components/Transcript/Transcript.jsx';
import StageLayout from '../../components/StageLayout/StageLayout.jsx';
import DoctorPanel from '../../components/DoctorPanel/DoctorPanel.jsx';
import './Conversation.css';

export default function Conversation({
  mascotState,
  stage,
  externalPatientDataEnabled,
  onSendMessage,
  onEndSession,
  transcriptLines,
  doctorList,
  onSelectDoctor,
  micActive,
  onToggleMic,
  awaitingConfirmation,
  onConfirm,
}) {
  const [message, setMessage] = useState('');
  const ended = stage === 'session_ended';
  const awaitingStaff = stage === 'staff_handoff';

  function submitMessage(event) {
    event.preventDefault();
    if (message.trim()) {
      onSendMessage(message.trim());
      setMessage('');
    }
  }

  // panelActive is DERIVED from doctorList presence, per spec — never a
  // separately managed flag, so there's no way for UI and data to drift apart.
  const panelActive = Boolean(doctorList && doctorList.length > 0);

  return (
    <div className="conversation">
      {externalPatientDataEnabled && <p role="status">This kiosk can send patient information to services outside the hospital network.</p>}
      <StageLayout
        panelActive={panelActive}
        mascotSlot={<Mascot state={mascotState} />}
        transcriptSlot={<Transcript lines={transcriptLines} />}
        panelSlot={<DoctorPanel items={doctorList} onSelect={onSelectDoctor} />}
      />

      {awaitingStaff && <p role="alert">Please alert a nearby hospital staff member immediately.</p>}
      {ended && <p role="status">Session ended. Start a new session to continue.</p>}
      {mascotState === 'processing' && <p role="status">Processing your message…</p>}

      {!ended && (
        <form className="conversation__controls" onSubmit={submitMessage}>
          <input
            aria-label="Type your message"
            placeholder="Type your message"
            maxLength={2000}
            value={message}
            onChange={(event) => setMessage(event.target.value)}
          />
          <button type="submit" disabled={!message.trim()}>Send</button>
        </form>
      )}

      <div className="conversation__controls">
        <button type="button" onClick={onEndSession}>End session</button>
        {!ended && (
        <button
          type="button"
          className={`conversation__mic-button${micActive ? ' conversation__mic-button--active' : ''}`}
          onClick={onToggleMic}
        >
          {micActive ? 'Listening… tap to stop' : 'Tap to speak'}
        </button>
        )}

        {!ended && awaitingConfirmation && (
          <button type="button" className="conversation__confirm-button" onClick={onConfirm}>
            Confirm and get token
          </button>
        )}
      </div>
    </div>
  );
}
import { useState, useCallback, useEffect } from 'react';
import { SCREEN, nextScreen } from '../../state/sessionMachine.js';
import useVoiceSession from '../../hooks/useVoiceSession.js';
import Welcome from '../../screens/Welcome/Welcome.jsx';
import Conversation from '../../screens/Conversation/Conversation.jsx';
import TokenDisplay from '../../screens/TokenDisplay/TokenDisplay.jsx';

const HOSPITAL_ID = Number(import.meta.env.VITE_HOSPITAL_ID || 1);
const KIOSK_ID = Number(import.meta.env.VITE_KIOSK_ID || 1);

// The address a patient's phone can reach the frontend at (used inside the QR code).
const PUBLIC_BASE_URL = (import.meta.env.VITE_PUBLIC_BASE_URL || window.location.origin).replace(/\/$/, '');

const CONVERSATION_SCREENS = [SCREEN.CONVERSATION, SCREEN.EMERGENCY];

function micErrorMessage(err) {
  const name = err?.name;
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Microphone access was blocked. You can type your answers below instead.';
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
    return 'No microphone was found. You can type your answers below instead.';
  }
  if (name === 'NotReadableError') {
    return 'The microphone is busy or unavailable. You can type your answers below instead.';
  }
  return err?.message || 'Could not start the microphone. You can type your answers below instead.';
}

export default function AssistantShell() {
  const [screen, setScreen] = useState(SCREEN.WELCOME);
  const [token, setToken] = useState(null);

  const handleTokenIssued = useCallback((issuedToken) => {
    // Drop any pending session/auth state from earlier screens before showing the token.
    setToken(issuedToken);
    setScreen((current) => nextScreen(current, 'token_issued'));
  }, []);

  const handleEmergency = useCallback(() => {
    setScreen((current) => nextScreen(current, 'emergency_escalation'));
  }, []);

  const voiceSession = useVoiceSession({
    hospitalId: HOSPITAL_ID,
    kioskId: KIOSK_ID,
    onTokenIssued: handleTokenIssued,
    onEmergency: handleEmergency,
  });

  const { connect, disconnect, startListening, stopListening, sendMessage, reportError } = voiceSession;

  useEffect(() => {
    const closeSession = () => disconnect();
    window.addEventListener('pagehide', closeSession);
    return () => {
      window.removeEventListener('pagehide', closeSession);
      closeSession();
    };
  }, [disconnect]);

  const handleStart = useCallback(() => {
    setToken(null);
    connect();
    setScreen((current) => nextScreen(current, 'start'));
  }, [connect]);

  const handleReset = useCallback(() => {
    disconnect();
    setToken(null);
    setScreen((current) => nextScreen(current, 'reset'));
  }, [disconnect]);

  const handleToggleMic = useCallback(async () => {
    if (voiceSession.micActive) {
      stopListening();
      return;
    }
    try {
      await startListening();
    } catch (err) {
      // Most likely mic permission denied or no mic present. Surface it so
      // the patient knows they can fall back to the text box instead.
      reportError(micErrorMessage(err));
    }
  }, [voiceSession.micActive, startListening, stopListening, reportError]);

  if (screen === SCREEN.WELCOME) {
    return <Welcome onStart={handleStart} />;
  }

  if (CONVERSATION_SCREENS.includes(screen)) {
    return (
      <Conversation
        mascotState={voiceSession.mascotState}
        transcriptLines={voiceSession.transcriptLines}
        doctorList={voiceSession.doctorList}
        onSelectDoctor={voiceSession.sendSelection}
        micActive={voiceSession.micActive}
        onToggleMic={handleToggleMic}
        onSendText={sendMessage}
        stage={voiceSession.currentStage}
        emergency={voiceSession.emergency}
        awaitingConfirmation={voiceSession.awaitingConfirmation}
        statusError={voiceSession.statusError}
        connected={voiceSession.connected}
        onConfirm={voiceSession.confirmEnd}
        onStartOver={handleReset}
      />
    );
  }

  if (screen === SCREEN.TOKEN) {
    const slipUrl = token?.slip_id ? `${PUBLIC_BASE_URL}/s/${token.slip_id}` : null;
    return (
      <TokenDisplay
        token={token?.token_number ?? token}
        slipUrl={slipUrl}
        onReset={handleReset}
      />
    );
  }

  return null;
}

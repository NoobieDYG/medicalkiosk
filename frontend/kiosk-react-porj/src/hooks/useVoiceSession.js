import { useState, useRef, useCallback, useEffect } from 'react';
import TriageSocket, { WS_PROTOCOL_VERSION } from '../lib/websocket';
import { MicRecorder, TtsPlayer } from '../lib/audio';

const WS_URL_BASE = (
  import.meta.env.VITE_WS_URL || 'ws://localhost:8000/api/v1/triage/ws/kiosk'
).replace(/\/$/, ''); // hospital and kiosk IDs are appended at connection time
const READY_TO_FINALIZE_STAGE = 'ready_to_finalize';
const EMERGENCY_STAGE = 'emergency_escalation';

const DEFAULT_EMERGENCY = {
  title: 'Urgent staff assistance needed',
  message: 'Please speak to a staff member at the front desk right away.',
  actions: [],
};

function normalizeEmergency(message) {
  const actions = Array.isArray(message.actions)
    ? message.actions
        .map((action) => {
          if (typeof action === 'string') return { label: action };
          if (action && typeof action === 'object' && action.label) return action;
          return null;
        })
        .filter(Boolean)
    : [];
  return {
    title: message.title || DEFAULT_EMERGENCY.title,
    message: message.message || DEFAULT_EMERGENCY.message,
    actions,
  };
}

// Session data lives only in React state (never in browser storage).
// It is cleared whenever a session ends: reset, disconnect, or token issued.
const EMPTY_SESSION = {
  transcriptLines: [],
  doctorList: null,
  selectedDoctor: null,
  awaitingConfirmation: false,
  emergency: null,
  sessionId: null,
  currentStage: null,
};

function matchDoctorFromText(text, doctors) {
  if (!text || !Array.isArray(doctors) || doctors.length === 0) return null;
  const lower = String(text).toLowerCase();
  return (
    doctors.find((doctor) => doctor?.name && lower.includes(String(doctor.name).toLowerCase())) || null
  );
}

export default function useVoiceSession({ hospitalId, kioskId, onTokenIssued, onEmergency } = {}) {
  const [mascotState, setMascotState] = useState('idle'); // idle | listening | processing | talking
  const [transcriptLines, setTranscriptLines] = useState([]);
  const [doctorList, setDoctorList] = useState(null);
  const [selectedDoctor, setSelectedDoctor] = useState(null);
  const [awaitingConfirmation, setAwaitingConfirmation] = useState(false);
  const [emergency, setEmergency] = useState(null);
  const [sessionId, setSessionId] = useState(null);
  const [currentStage, setCurrentStage] = useState(null);
  const [micActive, setMicActive] = useState(false);
  const [statusError, setStatusError] = useState(null);
  const [connected, setConnected] = useState(false);

  const socketRef = useRef(null);
  const micRef = useRef(null);
  const ttsRef = useRef(null);
  const lastDoctorListRef = useRef([]);
  const onTokenIssuedRef = useRef(onTokenIssued);
  const onEmergencyRef = useRef(onEmergency);

  useEffect(() => {
    onTokenIssuedRef.current = onTokenIssued;
    onEmergencyRef.current = onEmergency;
  }, [onTokenIssued, onEmergency]);

  const stopMic = useCallback(() => {
    const mic = micRef.current;
    micRef.current = null;
    mic?.stop();
    setMicActive(false);
  }, []);

  const clearSession = useCallback(() => {
    stopMic();
    ttsRef.current?.clear();
    setTranscriptLines(EMPTY_SESSION.transcriptLines);
    setDoctorList(EMPTY_SESSION.doctorList);
    setSelectedDoctor(EMPTY_SESSION.selectedDoctor);
    lastDoctorListRef.current = [];
    setAwaitingConfirmation(EMPTY_SESSION.awaitingConfirmation);
    setEmergency(EMPTY_SESSION.emergency);
    setSessionId(EMPTY_SESSION.sessionId);
    setCurrentStage(EMPTY_SESSION.currentStage);
    setStatusError(null);
    setMascotState('idle');
  }, [stopMic]);

  const disconnect = useCallback(() => {
    clearSession();
    socketRef.current?.disconnect();
    socketRef.current = null;
    setConnected(false);
  }, [clearSession]);

  const connect = useCallback(() => {
    if (socketRef.current) return;
    clearSession();
    ttsRef.current?.close();
    ttsRef.current = new TtsPlayer();

    const socket = new TriageSocket({
      onOpen: () => {
        setConnected(true);
        setMascotState('idle');
      },
      onTextMessage: (message) => {
        switch (message.type) {
          case 'assistant_text': {
            setStatusError(null);
            setMascotState('talking');
            setTranscriptLines((lines) => [...lines, message.text]);
            if (message.session_id) setSessionId(message.session_id);
            const matchedDoctor = matchDoctorFromText(message.text, lastDoctorListRef.current);
            if (matchedDoctor) setSelectedDoctor(matchedDoctor);
            if (message.stage) {
              setCurrentStage(message.stage);
              // Stage is authoritative and rides on every assistant_text message,
              // so derive confirmation state from it instead of trusting a single
              // event type. This self-corrects if the patient branches away from
              // finalize (e.g. "change doctor") after being asked to confirm.
              setAwaitingConfirmation(message.stage === READY_TO_FINALIZE_STAGE);
              if (message.stage === EMERGENCY_STAGE) {
                setEmergency((current) => current || normalizeEmergency({}));
                setDoctorList(null);
              }
            }
            break;
          }
          case 'structured_data':
            if (message.kind === 'doctor_list') {
              const items = Array.isArray(message.items) ? message.items : [];
              lastDoctorListRef.current = items;
              setDoctorList(items);
              setSelectedDoctor(null);
            }
            break;
          case 'awaiting_confirmation':
            setAwaitingConfirmation(true);
            if (message.stage) {
              setCurrentStage(message.stage);
              if (message.stage !== READY_TO_FINALIZE_STAGE) setAwaitingConfirmation(false);
            }
            break;
          case 'emergency_escalation': {
            const details = normalizeEmergency(message);
            setEmergency(details);
            setCurrentStage(message.stage || EMERGENCY_STAGE);
            setAwaitingConfirmation(false);
            setDoctorList(null);
            stopMic();
            setMascotState('idle');
            ttsRef.current?.clear();
            onEmergencyRef.current?.(details);
            break;
          }
          case 'token_issued':
            // Session is finalized and the backend is closing the connection.
            // Drop patient data before handing the token to the shell; the
            // token itself is kept by AssistantShell for the Token screen.
            clearSession();
            setConnected(false);
            onTokenIssuedRef.current?.(message.token);
            break;
          case 'error':
            setStatusError(message.detail || 'Something went wrong. Please try again.');
            setTranscriptLines((lines) => [...lines, `⚠ ${message.detail}`]);
            setMascotState('idle');
            break;
          default:
            break;
        }
      },
      onBinaryMessage: (arrayBuffer) => {
        setMascotState('talking');
        ttsRef.current?.enqueue(arrayBuffer);
      },
      onClose: ({ intentional } = {}) => {
        if (socketRef.current !== socket) return;
        socketRef.current = null;
        setConnected(false);
        stopMic();
        if (intentional) return;
        // Unexpected close: drop patient data the same way a reset does.
        clearSession();
        setStatusError('Connection lost. Please start over.');
      },
      onError: () => {
        setStatusError('Connection problem. Please use the text box or start over.');
      },
    });

    const url = `${WS_URL_BASE}/${hospitalId}/${kioskId}`;
    socket.connect(url);
    socketRef.current = socket;
  }, [hospitalId, kioskId, clearSession, stopMic]);

  const expireSession = useCallback(() => {
    socketRef.current = null;
    clearSession();
    setConnected(false);
    setStatusError('This session has expired. Please start over.');
  }, [clearSession]);

  // Release mic/audio resources if the component unmounts mid-session.
  useEffect(
    () => () => {
      micRef.current?.stop();
      micRef.current = null;
      socketRef.current?.disconnect();
      socketRef.current = null;
      ttsRef.current?.close();
      ttsRef.current = null;
    },
    []
  );

  const startListening = useCallback(async () => {
    if (!socketRef.current || !socketRef.current.isConnected()) {
      throw new Error('Not connected yet. Please wait a moment or type your answer.');
    }
    if (micRef.current) return;

    const mic = new MicRecorder({
      onSpeechStart: () => setMascotState('listening'),
      onSpeechEnd: (blob) => {
        setMascotState('processing');
        blob
          .arrayBuffer()
          .then((buf) => {
            if (!socketRef.current?.sendBinary(buf)) {
              setMascotState('idle');
              setStatusError('Connection lost. Please start over.');
            }
          })
          .catch(() => {
            setMascotState('idle');
            setStatusError('Could not process your voice. Please type your answer instead.');
          });
      },
    });

    try {
      await mic.start();
    } catch (err) {
      mic.stop();
      setMicActive(false);
      setMascotState('idle');
      throw err;
    }
    micRef.current = mic;
    setMicActive(true);
    setStatusError(null);
  }, []);

  const stopListening = useCallback(() => {
    stopMic();
    setMascotState('idle');
  }, [stopMic]);

  const sendMessage = useCallback((text) => {
    const trimmed = typeof text === 'string' ? text.trim() : '';
    if (!trimmed) return false;
    const sent = socketRef.current?.send({ type: 'message', text: trimmed });
    if (!sent) {
      setStatusError('Not connected. Please wait or start over.');
      return false;
    }
    setStatusError(null);
    setTranscriptLines((lines) => [...lines, trimmed]);
    setMascotState('processing');
    return true;
  }, []);

  const sendSelection = useCallback((doctorId) => {
    const sent = socketRef.current?.send({ type: 'selection', kind: 'doctor', id: doctorId });
    if (!sent) {
      setStatusError('Not connected. Please wait or start over.');
      return;
    }
    const match =
      lastDoctorListRef.current.find((doctor) => doctor?.id === doctorId) ||
      lastDoctorListRef.current.find((doctor) => Number(doctor?.id) === Number(doctorId)) ||
      null;
    setStatusError(null);
    setSelectedDoctor(match);
    setDoctorList(null);
    setMascotState('processing');
  }, []);

  const confirmEnd = useCallback(() => {
    const sent = socketRef.current?.send({ type: 'end' });
    if (!sent) {
      setStatusError('Not connected. Please wait or start over.');
      return;
    }
    setStatusError(null);
    setMascotState('processing');
  }, []);

  const reportError = useCallback((message) => {
    setStatusError(message);
  }, []);

  return {
    mascotState,
    transcriptLines,
    doctorList,
    selectedDoctor,
    awaitingConfirmation,
    emergency,
    sessionId,
    currentStage,
    micActive,
    statusError,
    connected,
    protocolVersion: WS_PROTOCOL_VERSION,
    connect,
    disconnect,
    clearSession,
    expireSession,
    startListening,
    stopListening,
    sendMessage,
    sendSelection,
    confirmEnd,
    reportError,
  };
}

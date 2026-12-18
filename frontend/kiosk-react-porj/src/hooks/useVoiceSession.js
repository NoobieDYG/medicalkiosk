import { useState, useRef, useCallback } from 'react';
import TriageSocket from '../lib/websocket';
import { MicRecorder, TtsPlayer } from '../lib/audio';

const WS_PROTOCOL = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
const WS_URL_BASE = `${WS_PROTOCOL}//${window.location.host}/api/v1/ws/kiosk`;
const READY_TO_FINALIZE_STAGE = 'ready_to_finalize';

export default function useVoiceSession({ hospitalId, kioskId, onTokenIssued }) {
  const [mascotState, setMascotState] = useState('idle'); // idle | listening | processing | talking
  const [transcriptLines, setTranscriptLines] = useState([]);
  const [doctorList, setDoctorList] = useState(null);
  const [awaitingConfirmation, setAwaitingConfirmation] = useState(false);
  const [externalPatientDataEnabled, setExternalPatientDataEnabled] = useState(false);
  const [stage, setStage] = useState(null);
  const [micActive, setMicActive] = useState(false);

  const socketRef = useRef(null);
  const micRef = useRef(null);
  const ttsRef = useRef(null);

  const stopMic = useCallback(() => {
    micRef.current?.stop();
    micRef.current = null;
    setMicActive(false);
  }, []);

  const connect = useCallback(() => {
    const socket = new TriageSocket({
      onOpen: () => setMascotState('idle'),
      onTextMessage: (message) => {
        switch (message.type) {
          case 'assistant_text':
            setMascotState('idle');
            setStage(message.stage);
            if (message.stage === "greeting") setExternalPatientDataEnabled(Boolean(message.external_patient_data_enabled));
            if (message.stage !== 'awaiting_doctor_choice') setDoctorList(null);
            setTranscriptLines((lines) => [...lines, message.text]);
            // Stage is authoritative and rides on every assistant_text message,
            // so derive confirmation state from it instead of trusting a single
            // event type. This self-corrects if the patient branches away from
            // finalize (e.g. "change doctor") after being asked to confirm.
            setAwaitingConfirmation(message.stage === READY_TO_FINALIZE_STAGE);
            break;
          case 'structured_data':
            if (message.kind === 'doctor_list') {
              setDoctorList(message.items);
            }
            break;
          case 'awaiting_confirmation':
            setAwaitingConfirmation(true);
            break;
          case 'token_issued':
            // Session is finalized and the backend is closing the connection.
            // Stop the mic so it doesn't try to send onto a dead socket, and
            // clear any leftover doctor list / confirmation UI.
            stopMic();
            setDoctorList(null);
            setAwaitingConfirmation(false);
            setMascotState('idle');
            setTranscriptLines([]);
            ttsRef.current?.close();
            ttsRef.current = null;
            setStage(null);
            onTokenIssued?.(message.token);
            break;
          case 'session_expired':
            stopMic();
            setStage('session_ended');
            setTranscriptLines([]);
            setDoctorList(null);
            setAwaitingConfirmation(false);
            break;
          case 'error':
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
      onClose: () => {
        if (socketRef.current !== socket) return;
        socketRef.current = null;
        stopMic();
        setTranscriptLines([]);
        setDoctorList(null);
        setAwaitingConfirmation(false);
        setStage('session_ended');
        ttsRef.current?.close();
        ttsRef.current = null;
      },
      onError: () => {
        setTranscriptLines((lines) => [...lines, '⚠ Connection lost. Please restart.']);
      },
    });

    const url = `${WS_URL_BASE}/${hospitalId}/${kioskId}`;
    socket.connect(url);
    socketRef.current = socket;
    try {
      ttsRef.current = new TtsPlayer();
    } catch {
      ttsRef.current = null;
    }
  }, [hospitalId, kioskId, onTokenIssued, stopMic]);

  const disconnect = useCallback(() => {
    stopMic();
    setTranscriptLines([]);
    setDoctorList(null);
    setStage(null);
    ttsRef.current?.close();
    ttsRef.current = null;
    setAwaitingConfirmation(false);
    socketRef.current?.disconnect();
    socketRef.current = null;
  }, [stopMic]);

  const startListening = useCallback(async () => {
    if (!socketRef.current || micRef.current) return;

    const mic = new MicRecorder({
      onSpeechStart: () => setMascotState('listening'),
      onSpeechEnd: (blob) => {
        setMascotState('processing');
        blob.arrayBuffer().then((buf) => socketRef.current?.sendBinary(buf));
      },
    });

    await mic.start();
    micRef.current = mic;
    setMicActive(true);
  }, []);

  const stopListening = useCallback(() => {
    stopMic();
    setMascotState('idle');
  }, [stopMic]);

  const sendMessage = useCallback((text) => {
    if (!socketRef.current?.isConnected()) return;
    socketRef.current.send({ type: 'message', text });
    setTranscriptLines((lines) => [...lines, text]);
    setMascotState('processing');
  }, []);

  const sendSelection = useCallback((doctorId) => {
    socketRef.current?.send({ type: 'selection', kind: 'doctor', id: doctorId });
    setDoctorList(null);
  }, []);

  const confirmEnd = useCallback(() => {
    socketRef.current?.send({ type: 'end' });
  }, []);

  return {
    mascotState,
    stage,
    externalPatientDataEnabled,
    transcriptLines,
    doctorList,
    awaitingConfirmation,
    micActive,
    connect,
    disconnect,
    startListening,
    stopListening,
    sendMessage,
    sendSelection,
    confirmEnd,
  };
}
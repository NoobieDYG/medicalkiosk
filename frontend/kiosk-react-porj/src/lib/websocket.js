// Thin wrapper around the native WebSocket API. Centralizes connection
// lifecycle, JSON (text) vs binary framing, and protocol-version checks
// so hooks/components don't touch `new WebSocket` directly.
//
// Server JSON text frames carry `{"api_version":"v1","type":"...", ...}`.
// Legacy frames without `api_version` are still accepted so older backends
// keep working; frames stamped with a different version are ignored.

export const WS_PROTOCOL_VERSION = 'v1';

export function isSupportedServerFrame(message) {
  if (!message || typeof message !== 'object' || typeof message.type !== 'string') return false;
  if (message.api_version === undefined || message.api_version === null) return true;
  return message.api_version === WS_PROTOCOL_VERSION;
}

export default class TriageSocket {
  constructor({ onOpen, onTextMessage, onBinaryMessage, onClose, onError } = {}) {
    this.socket = null;
    this.closedByClient = false;
    this.onOpen = onOpen;
    this.onTextMessage = onTextMessage;
    this.onBinaryMessage = onBinaryMessage;
    this.onClose = onClose;
    this.onError = onError;
  }

  connect(url) {
    if (this.socket) return;

    const socket = new WebSocket(url);
    socket.binaryType = 'arraybuffer';
    this.socket = socket;
    this.closedByClient = false;

    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.onOpen?.();
    };

    socket.onmessage = (event) => {
      if (this.socket !== socket) return;
      if (typeof event.data === 'string') {
        let message;
        try {
          message = JSON.parse(event.data);
        } catch {
          return; // ignore malformed frames rather than crash the session
        }
        if (!isSupportedServerFrame(message)) return;
        this.onTextMessage?.(message);
      } else {
        this.onBinaryMessage?.(event.data); // ArrayBuffer
      }
    };

    socket.onclose = (event) => {
      if (this.socket !== socket) return;
      this.socket = null;
      this.onClose?.({ intentional: this.closedByClient, code: event?.code ?? null });
    };

    socket.onerror = (err) => {
      if (this.socket !== socket) return;
      this.onError?.(err);
    };
  }

  disconnect() {
    const socket = this.socket;
    this.socket = null;
    this.closedByClient = true;
    socket?.close();
  }

  isConnected() {
    return this.socket?.readyState === WebSocket.OPEN;
  }

  send(obj) {
    if (!this.isConnected()) return false;
    const frame = obj?.api_version ? obj : { api_version: WS_PROTOCOL_VERSION, ...obj };
    this.socket.send(JSON.stringify(frame));
    return true;
  }

  sendBinary(arrayBufferOrBlob) {
    if (!this.isConnected()) return false;
    this.socket.send(arrayBufferOrBlob);
    return true;
  }
}

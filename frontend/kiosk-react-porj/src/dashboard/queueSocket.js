import { API_BASE, getStoredToken, refreshAccessToken } from './doctorApi.js';

const WS_PROTOCOL_VERSION = 'v1';
const MAX_RETRY_MS = 15000;

export function staffQueueWsUrl() {
  const httpBase = API_BASE.replace(/\/api\/v1$/, '');
  if (httpBase) {
    return `${httpBase.replace(/^http/, 'ws')}/api/v1/doctor/ws/queue`;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/api/v1/doctor/ws/queue`;
}

export function connectStaffQueue({ onReady, onEvent, onStatus } = {}) {
  let closed = false;
  let socket = null;
  let retryTimer = null;
  let retryMs = 1000;
  let authed = false;

  const setStatus = (status) => onStatus?.(status);

  const scheduleReconnect = () => {
    if (closed) return;
    setStatus('reconnecting');
    retryTimer = window.setTimeout(() => {
      retryMs = Math.min(retryMs * 2, MAX_RETRY_MS);
      connect();
    }, retryMs);
  };

  const connect = async () => {
    if (closed) return;
    window.clearTimeout(retryTimer);
    setStatus(authed ? 'reconnecting' : 'connecting');

    let token = getStoredToken();
    if (!token) {
      token = await refreshAccessToken();
    }
    if (!token || closed) {
      setStatus('offline');
      return;
    }

    socket = new WebSocket(staffQueueWsUrl());
    socket.onopen = () => {
      socket.send(
        JSON.stringify({
          api_version: WS_PROTOCOL_VERSION,
          type: 'auth',
          access_token: token,
        })
      );
    };
    socket.onmessage = (event) => {
      if (typeof event.data !== 'string') return;
      let message;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      if (message?.api_version && message.api_version !== WS_PROTOCOL_VERSION) return;
      if (message.type === 'queue.ready') {
        authed = true;
        retryMs = 1000;
        setStatus('live');
        onReady?.(message);
        return;
      }
      if (message.type === 'queue.updated') {
        onEvent?.(message);
        return;
      }
      if (message.type === 'error' && message.code === 'unauthorized') {
        refreshAccessToken().finally(() => {
          socket?.close();
        });
      }
    };
    socket.onclose = () => {
      socket = null;
      if (!closed) scheduleReconnect();
    };
    socket.onerror = () => {
      socket?.close();
    };
  };

  connect();

  return () => {
    closed = true;
    window.clearTimeout(retryTimer);
    socket?.close();
    socket = null;
  };
}

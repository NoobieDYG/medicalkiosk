import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from './AuthContext.jsx';
import { apiFetch } from './doctorApi.js';
import { formatDateTime, formatTime } from './format.js';
import { connectStaffQueue } from './queueSocket.js';
import { canEditSlip, queueTitle } from './roles.js';

const SAFETY_POLL_MS = 20000;
const HIGHLIGHT_MS = 4000;

export default function TokenListPage({ scope }) {
  const navigate = useNavigate();
  const { doctor } = useAuth();
  const [tokens, setTokens] = useState(null);
  const [error, setError] = useState('');
  const [liveStatus, setLiveStatus] = useState(scope === 'current' ? 'connecting' : 'idle');
  const [freshIds, setFreshIds] = useState(() => new Set());
  const knownIdsRef = useRef(new Set());
  const primedRef = useRef(false);
  const highlightTimerRef = useRef(null);

  const applyTokens = useCallback((data) => {
    const list = Array.isArray(data) ? data : [];
    const nextIds = new Set(list.map((token) => token.visit_id));
    if (primedRef.current) {
      const arrived = list
        .filter((token) => !knownIdsRef.current.has(token.visit_id))
        .map((token) => token.visit_id);
      if (arrived.length > 0) {
        setFreshIds(new Set(arrived));
        window.clearTimeout(highlightTimerRef.current);
        highlightTimerRef.current = window.setTimeout(() => setFreshIds(new Set()), HIGHLIGHT_MS);
      }
    }
    primedRef.current = true;
    knownIdsRef.current = nextIds;
    setTokens(list);
    setError('');
  }, []);

  const load = useCallback(
    (cancelledRef) =>
      apiFetch(`/doctor/tokens?scope=${scope}`)
        .then((data) => {
          if (cancelledRef.current) return;
          applyTokens(data);
        })
        .catch((err) => {
          if (!cancelledRef.current) setError(err.message);
        }),
    [applyTokens, scope]
  );

  useEffect(() => {
    const cancelledRef = { current: false };
    setTokens(null);
    setError('');
    knownIdsRef.current = new Set();
    primedRef.current = false;
    setFreshIds(new Set());
    load(cancelledRef);

    if (scope !== 'current') {
      setLiveStatus('idle');
      return () => {
        cancelledRef.current = true;
        window.clearTimeout(highlightTimerRef.current);
      };
    }

    const disconnect = connectStaffQueue({
      onStatus: (status) => {
        if (!cancelledRef.current) setLiveStatus(status);
      },
      onReady: () => load(cancelledRef),
      onEvent: () => load(cancelledRef),
    });

    const timer = setInterval(() => load(cancelledRef), SAFETY_POLL_MS);
    return () => {
      cancelledRef.current = true;
      disconnect();
      clearInterval(timer);
      window.clearTimeout(highlightTimerRef.current);
    };
  }, [load, scope]);

  const isHistory = scope === 'past';
  const title = isHistory ? 'History' : queueTitle(doctor.role);
  const empty = isHistory ? 'No completed visits yet.' : 'No patients waiting right now.';
  const countLabel = isHistory
    ? `${tokens?.length ?? 0} completed`
    : `${tokens?.length ?? 0} waiting`;

  const describe = (token) => {
    const parts = [];
    if (token.age != null) parts.push(`${token.age} yrs`);
    if (token.gender) parts.push(token.gender);
    if (token.department) parts.push(token.department);
    return parts.join(' · ');
  };

  const retry = () => {
    const cancelledRef = { current: false };
    setError('');
    load(cancelledRef);
  };

  const liveLabel =
    liveStatus === 'live'
      ? 'Live'
      : liveStatus === 'reconnecting'
        ? 'Reconnecting…'
        : liveStatus === 'connecting'
          ? 'Connecting…'
          : null;

  return (
    <div className="dr-page">
      <header className="dr-page-head">
        <div>
          <h1 className="dr-page-title">{title}</h1>
          <p className="dr-page-lead">
            {isHistory
              ? canEditSlip(doctor.role)
                ? 'Completed visits for review and slip reprinting. The list shows the latest 50 visits.'
                : 'Completed visits for review. The list shows the latest 50 visits.'
              : canEditSlip(doctor.role)
                ? 'Open a token to review intake, complete the visit, and print the OPD slip.'
                : 'Open a token to review intake and the current slip.'}
          </p>
        </div>
        <div className="dr-page-head-meta">
          {!isHistory && liveLabel && (
            <p className={`dr-live-pill dr-live-pill--${liveStatus}`}>{liveLabel}</p>
          )}
          {tokens !== null && <p className="dr-count-pill">{countLabel}</p>}
        </div>
      </header>

      {error && (
        <div className="dr-error-row">
          <p className="dr-error">{error}</p>
          <button type="button" className="dr-btn dr-btn--secondary" onClick={retry}>
            Retry
          </button>
        </div>
      )}
      {tokens === null && !error && <p className="dr-muted">Loading queue…</p>}
      {tokens !== null && tokens.length === 0 && (
        <div className="dr-empty">
          <p className="dr-empty-title">{empty}</p>
          <p className="dr-muted">
            {isHistory
              ? 'Completed visits will appear here after a slip is closed.'
              : 'New kiosk tokens will show up here automatically.'}
          </p>
        </div>
      )}

      {tokens !== null && tokens.length > 0 && (
        <ul className="dr-token-list">
          {tokens.map((token) => {
            const waiting = token.status !== 'completed';
            const fresh = freshIds.has(token.visit_id);
            return (
              <li key={token.visit_id}>
                <button
                  type="button"
                  className={`dr-token-card${fresh ? ' dr-token-card--fresh' : ''}`}
                  onClick={() => navigate(`/dr/visit/${token.visit_id}`)}
                >
                  <span className="dr-token-number">#{token.token_number}</span>
                  <span className="dr-token-main">
                    <span className="dr-token-name">{token.patient_name}</span>
                    <span className="dr-token-meta">{describe(token) || 'Details pending'}</span>
                  </span>
                  <span className={`dr-badge ${waiting ? 'dr-badge--wait' : 'dr-badge--done'}`}>
                    {waiting ? 'Waiting' : 'Completed'}
                  </span>
                  <span className="dr-token-time">
                    {isHistory
                      ? `Completed ${formatDateTime(token.completed_at)}`
                      : `Checked in ${formatTime(token.created_at)}`}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

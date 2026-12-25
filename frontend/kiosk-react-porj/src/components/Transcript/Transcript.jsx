import { useEffect, useRef } from 'react';
import './Transcript.css';

// Renders conversation lines. The latest line is promoted as the mascot's
// current speech bubble; older lines recede as history. Auto-scrolls to
// the latest line as new ones arrive.
export default function Transcript({ lines }) {
  const listRef = useRef(null);

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [lines]);

  if (lines.length === 0) {
    return (
      <div className="transcript transcript--empty" ref={listRef}>
        <p className="transcript__placeholder">I'll speak here. You can talk or type your answers.</p>
      </div>
    );
  }

  const history = lines.slice(0, -1);
  const latest = lines[lines.length - 1];

  return (
    <div className="transcript" ref={listRef}>
      {history.length > 0 && (
        <div className="transcript__history">
          {history.map((line, i) => (
            <p key={i} className="transcript__line">
              {line}
            </p>
          ))}
        </div>
      )}
      <p className="transcript__bubble" aria-live="polite">
        {latest}
      </p>
    </div>
  );
}

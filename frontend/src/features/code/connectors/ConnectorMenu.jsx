import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Blocks } from 'lucide-react';
import { getSession, listConnectors, setSessionConnectors } from '../codeApi';
import { toggled, usableCount } from './choice.js';

/** Which of the person's Nova connectors this session's agent may use. All start off. */
export default function ConnectorMenu({ sessionId, running = false }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null); // { enabled, limit, connectors }
  const [chosen, setChosen] = useState([]);
  const [problem, setProblem] = useState('');
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [found, session] = await Promise.all([listConnectors(), getSession(sessionId)]);
      setData(found);
      setChosen(session.connectors || []);
      setProblem('');
    } catch (error) {
      setProblem(error.message);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  const flip = async (id) => {
    setSaving(true);
    setProblem('');
    try {
      const saved = await setSessionConnectors(sessionId, toggled(chosen, id));
      setChosen(saved.connectors);
    } catch (error) {
      setProblem(error.message);
    } finally {
      setSaving(false);
    }
  };

  const connectors = data?.connectors || [];
  const count = usableCount(connectors, chosen);
  return (
    <div className="relative" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}
      onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); } }}>
      <button type="button" onClick={() => { if (!open) load(); setOpen(!open); }} aria-expanded={open}
        aria-label={`Connectors, ${count} on`} title="Connectors"
        className={`flex h-8 items-center gap-1 rounded-full px-2 text-xs hover:bg-surface-muted ${count ? 'text-primary font-semibold' : 'text-text-secondary'}`}>
        <Blocks size={14} aria-hidden="true" />
        {count > 0 && <span>{count}</span>}
      </button>
      {open && (
        <div tabIndex={-1} className="absolute bottom-10 right-0 z-30 max-h-80 w-72 overflow-y-auto rounded-xl border border-border bg-surface p-1 text-xs shadow-xl">
          <p className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wide text-text-muted">Connectors</p>
          {data && !data.enabled && <p className="px-2 py-1.5 text-text-muted">Connectors aren't enabled on this server.</p>}
          {data?.enabled && !connectors.length && <p className="px-2 py-1.5 text-text-muted">Nothing connected yet. Connect one in Integrations.</p>}
          {connectors.map((c) => (
            <button key={c.id} type="button" role="switch" aria-checked={chosen.includes(c.id)}
              disabled={running || saving || (!c.tools && !chosen.includes(c.id))} onClick={() => flip(c.id)}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left hover:bg-surface-muted disabled:opacity-60">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-text-primary">{c.name}</span>
                <span className="block text-[11px] text-text-muted">{c.problem || `${c.tools} tool${c.tools === 1 ? '' : 's'}`}</span>
              </span>
              <span aria-hidden="true" className={`flex h-4 w-7 shrink-0 items-center rounded-full p-0.5 ${chosen.includes(c.id) ? 'justify-end bg-primary' : 'justify-start bg-surface-muted border border-border'}`}>
                <span className="h-3 w-3 rounded-full bg-white shadow" />
              </span>
            </button>
          ))}
          {running && connectors.length > 0 && <p className="px-2 py-1 text-[11px] text-text-muted">Stop the agent to change these.</p>}
          {problem && <p role="alert" className="px-2 py-1.5 text-red-600">{problem}</p>}
          <Link to="/integrations" className="block rounded-lg px-2 py-1.5 hover:bg-surface-muted">Manage in Integrations</Link>
        </div>
      )}
    </div>
  );
}

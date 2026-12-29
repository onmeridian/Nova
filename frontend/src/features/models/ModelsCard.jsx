import React, { useCallback, useEffect, useState } from 'react';
import { Plus } from 'lucide-react';
import Button from '../../components/Button';
import Card from '../../components/Card';
import {
  apiDeleteConnection, apiGetModelPolicy, apiGetModels, apiSaveModelPolicy, apiSaveModelPrefs,
} from '../../services/models.api.js';
import AddConnectionDialog from './AddConnectionDialog';
import ModelPicker from './ModelPicker';
import { PROVIDER_NAMES } from './modelList.js';

const OWN_PROVIDERS = ['openai', 'azure_openai', 'anthropic', 'openai_compatible'];

function Switch({ on, onChange, label, disabled }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled}
      onClick={() => onChange(!on)}
      className={`relative h-5 w-9 shrink-0 cursor-pointer rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${on ? 'bg-success' : 'bg-border'}`}>
      <span className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${on ? 'translate-x-4' : ''}`} />
    </button>
  );
}

const tested = (c) => {
  if (!c.last_tested) return 'Not tested';
  return `${c.last_test_ok ? 'Tested' : 'Test failed'} ${new Date(c.last_tested).toLocaleDateString()}`;
};

/** Settings → Models: defaults, Nova's models, your own providers and (admins) company rules. */
export default function ModelsCard() {
  const [data, setData] = useState(null);
  const [policy, setPolicy] = useState(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(null); // null | 'new' | connection
  const [confirmRemove, setConfirmRemove] = useState('');

  const load = useCallback(async () => {
    try {
      const found = await apiGetModels();
      setData(found);
      if (found.is_admin) setPolicy(await apiGetModelPolicy());
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const run = async (action) => {
    setError('');
    try {
      await action();
    } catch (err) {
      setError(err.message);
    }
    await load();
  };

  if (!data) {
    return <Card className="p-6"><p className="text-sm text-text-secondary">{error || 'Loading models…'}</p></Card>;
  }

  const hidden = data.company.filter((m) => m.state === 'hidden').map((m) => m.id);
  const setShown = (id, on) => run(() => apiSaveModelPrefs({ hidden: on ? hidden.filter((h) => h !== id) : [...hidden, id] }));
  const savePolicy = (changes) => run(() => apiSaveModelPolicy(changes));
  const flip = (list, item) => (list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);

  return (
    <>
      {error && <p role="alert" className="text-[13px] text-red-600">{error}</p>}

      <Card className="p-6">
        <h2 className="text-lg">Defaults</h2>
        <p className="mt-1 text-sm text-text-secondary">Used for new chats and new Nova Code sessions.</p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          {[['chat', 'Chats', data.models], ['code', 'Nova Code', data.models.filter((m) => m.supports_tools)]].map(([surface, title, list]) => (
            <div key={surface}>
              <span className="label-text">{title}</span>
              <ModelPicker models={list} value={data.defaults[surface]} up={false}
                onChange={(id) => run(() => apiSaveModelPrefs({ [`default_${surface}`]: id }))} />
              {!list.length && <p className="text-[13px] text-text-muted">No model available.</p>}
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-6">
        <h2 className="text-lg">Nova&apos;s models</h2>
        <p className="mt-1 text-sm text-text-secondary">Switch off the ones you don&apos;t want to see.</p>
        <ul className="mt-3 divide-y divide-border">
          {data.company.map((m) => (
            <li key={m.id} className="flex items-center gap-3 py-2.5">
              <span className="min-w-0 flex-1 truncate text-sm">{m.label}</span>
              <span className="text-xs text-text-muted">{PROVIDER_NAMES[m.provider] || m.provider}</span>
              {m.state === 'blocked'
                ? <span className="text-xs text-text-muted">Blocked by your admin</span>
                : <Switch on={m.state === 'on'} label={`Show ${m.label}`} onChange={(on) => setShown(m.id, on)} />}
            </li>
          ))}
          {!data.company.length && <li className="py-2.5 text-sm text-text-muted">Nova has no company models configured.</li>}
        </ul>
      </Card>

      <Card className="p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg">Your own models</h2>
            <p className="mt-1 text-sm text-text-secondary">
              {data.byok.enabled ? 'Use your own API key. It is stored encrypted and never shown again.' : 'Your admin has turned off your own models.'}
            </p>
          </div>
          {data.byok.enabled && data.byok.providers.length > 0 && (
            <Button variant="secondary" onClick={() => setEditing('new')}><Plus size={15} /> Add a model provider</Button>
          )}
        </div>
        <ul className="mt-3 divide-y divide-border">
          {data.connections.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm">{c.label} <span className="text-xs text-text-muted">{PROVIDER_NAMES[c.provider]} · {c.key_hint}</span></p>
                <p className="truncate text-xs text-text-secondary">{c.models.join(', ')} · {tested(c)}</p>
              </div>
              {confirmRemove === c.id ? (
                <>
                  <span className="text-xs text-text-secondary">Remove it and its key?</span>
                  <Button size="sm" variant="secondary" onClick={() => setConfirmRemove('')}>Cancel</Button>
                  <Button size="sm" variant="danger" onClick={() => run(async () => { await apiDeleteConnection(c.id); setConfirmRemove(''); })}>Remove</Button>
                </>
              ) : (
                <>
                  {data.byok.enabled && <Button size="sm" variant="ghost" onClick={() => setEditing(c)}>Edit</Button>}
                  <Button size="sm" variant="ghost" onClick={() => setConfirmRemove(c.id)}>Remove</Button>
                </>
              )}
            </li>
          ))}
          {!data.connections.length && <li className="py-2.5 text-sm text-text-muted">None yet.</li>}
        </ul>
      </Card>

      {data.is_admin && policy && (
        <Card className="p-6">
          <h2 className="text-lg">Company</h2>
          <p className="mt-1 text-sm text-text-secondary">These apply to everyone.</p>
          <div className="mt-3 flex items-center justify-between">
            <span className="text-sm">Bring your own key</span>
            <Switch on={policy.byok_enabled} label="Bring your own key" onChange={(on) => savePolicy({ byok_enabled: on })} />
          </div>
          <fieldset className="mt-3" disabled={!policy.byok_enabled}>
            <legend className="label-text">Allowed providers</legend>
            <div className="flex flex-wrap gap-x-5 gap-y-1.5">
              {OWN_PROVIDERS.map((p) => (
                <label key={p} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={policy.byok_providers.includes(p)}
                    onChange={() => savePolicy({ byok_providers: flip(policy.byok_providers, p) })} />
                  {PROVIDER_NAMES[p]}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset className="mt-4">
            <legend className="label-text">Block for everyone</legend>
            <div className="flex flex-col gap-1.5">
              {data.company.map((m) => (
                <label key={m.id} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={policy.blocked_models.includes(m.id)}
                    onChange={() => savePolicy({ blocked_models: flip(policy.blocked_models, m.id) })} />
                  {m.label}
                </label>
              ))}
            </div>
          </fieldset>
        </Card>
      )}

      {editing && (
        <AddConnectionDialog
          providers={editing === 'new' ? data.byok.providers : [editing.provider]}
          connection={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); load(); }}
        />
      )}
    </>
  );
}

import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import Button from '../../components/Button';
import { Input } from '../../components/FormInputs';
import { apiSaveConnection, apiTestConnection } from '../../services/models.api.js';
import { PROVIDER_NAMES } from './modelList.js';
import { OPENROUTER, formProviders, matching, preselect, providerOf } from './detect.js';

const NEEDS_ENDPOINT = ['azure_openai', 'openai_compatible'];
const NAMES = { ...PROVIDER_NAMES, foundry: 'Claude on Azure AI Foundry', openrouter: 'OpenRouter', openai_compatible: 'Other router (OpenAI-compatible)' };
const split = (text) => [...new Set(text.split(',').map((s) => s.trim()).filter(Boolean))];

/** Add or edit a connection. The key field is write-only: a saved key is never loaded back. */
export default function AddConnectionDialog({ providers, connection = null, onClose, onSaved }) {
  const [choice, setChoice] = useState(
    () => {
      if (!connection) return providers[0] || 'openai';
      if (connection.provider === 'anthropic' && connection.endpoint) return 'foundry';
      return connection.endpoint === OPENROUTER ? 'openrouter' : connection.provider;
    },
  );
  const [label, setLabel] = useState(connection?.label || '');
  const [endpoint, setEndpoint] = useState(connection?.endpoint || '');
  const [apiVersion, setApiVersion] = useState(connection?.api_version || '');
  const [key, setKey] = useState('');
  const [chosen, setChosen] = useState(connection?.models || []);
  const [typed, setTyped] = useState('');
  const [typing, setTyping] = useState(false); // only when the provider will not list its models
  const [found, setFound] = useState([]);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState(null); // { ok, text }
  const [busy, setBusy] = useState('');

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const provider = providerOf(choice);
  const azure = choice === 'azure_openai';
  const foundry = choice === 'foundry';
  const router = choice === 'openrouter';
  const needsEndpoint = !router && (foundry || NEEDS_ENDPOINT.includes(provider));
  const names = typing && typed.trim() ? split(typed) : chosen;
  const hasKey = Boolean(key.trim() || connection);
  const body = (models) => ({
    provider,
    label: label.trim() || NAMES[choice],
    endpoint: router ? OPENROUTER : needsEndpoint ? endpoint.trim() : '',
    api_version: azure ? apiVersion.trim() : '',
    models,
    ...(key.trim() ? { key: key.trim() } : {}),
  });

  /** Asks the provider what this key can use; resolves to the names to save, or [] when there is a choice to make. */
  const find = async () => {
    setBusy('test');
    setStatus(null);
    try {
      // without a new key, the saved connection is tested
      const result = await apiTestConnection(key.trim() || !connection ? body(typing ? split(typed) : []) : { id: connection.id });
      const list = result.models || [];
      setTyping((was) => was || Boolean(result.needs_name) || (result.ok && !list.length));
      if (!result.ok) {
        setStatus({ ok: false, text: result.error });
        return [];
      }
      setFound(list);
      const ticked = chosen.length ? chosen : preselect(list);
      setChosen(ticked);
      setStatus({ ok: true, text: ticked.length ? 'Connected.' : 'Connected. Tick the models you want.' });
      return ticked.length ? ticked : split(typed);
    } catch (err) {
      setStatus({ ok: false, text: err.message });
      return [];
    } finally {
      setBusy('');
    }
  };

  const save = async (e) => {
    e.preventDefault();
    const models = names.length ? names : await find();
    if (!models.length) return;
    setBusy('save');
    setStatus(null);
    try {
      await apiSaveConnection(body(models), connection?.id);
      setKey('');
      onSaved();
    } catch (err) {
      setStatus({ ok: false, text: err.message });
      setBusy('');
    }
  };

  const toggle = (name) => setChosen(
    chosen.includes(name) ? chosen.filter((m) => m !== name) : [...chosen, name],
  );
  const all = [...new Set([...chosen, ...found])];
  const offered = matching(all, query);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Model provider" onClick={(e) => e.stopPropagation()}
        className="panel max-h-[90vh] w-full max-w-md overflow-y-auto p-6">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg">{connection ? 'Edit provider' : 'Add a model provider'}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="cursor-pointer rounded-md p-1 text-text-muted hover:text-text-primary"><X size={18} /></button>
        </div>
        <form onSubmit={save} className="space-y-3" autoComplete="off">
          <div>
            <label htmlFor="conn-provider" className="label-text">Provider</label>
            <select id="conn-provider" className="input-field" value={choice} disabled={Boolean(connection)}
              onChange={(e) => { setChoice(e.target.value); setFound([]); setQuery(''); setChosen([]); setTyped(''); setTyping(false); setStatus(null); }}>
              {(connection ? [choice] : formProviders(providers)).map((p) => <option key={p} value={p}>{NAMES[p] || p}</option>)}
            </select>
          </div>
          <Input id="conn-key" label={connection ? `API key (leave empty to keep ${connection.key_hint})` : 'API key'}
            type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="new-password"
            spellCheck={false} required={!connection} />
          {needsEndpoint && (
            <Input id="conn-endpoint" label="Endpoint (public https address)" type="url" value={endpoint}
              placeholder={azure ? 'https://your-resource.openai.azure.com' : foundry ? 'https://your-resource.services.ai.azure.com' : 'https://api.example.com/v1'}
              onChange={(e) => setEndpoint(e.target.value)} required />
          )}
          {azure && <Input id="conn-version" label="API version (optional)" value={apiVersion} onChange={(e) => setApiVersion(e.target.value)} />}
          {all.length > 12 && (
            <Input id="conn-search" label={`Search ${all.length} models`} value={query} onChange={(e) => setQuery(e.target.value)} />
          )}
          {offered.length > 0 && (
            <div className="flex max-h-32 flex-wrap gap-1.5 overflow-y-auto" aria-label="Models to use">
              {offered.map((name) => (
                <button key={name} type="button" onClick={() => toggle(name)} aria-pressed={chosen.includes(name)}
                  className={`cursor-pointer rounded-full border px-2.5 py-1 text-xs ${chosen.includes(name) ? 'border-primary bg-primary/10 text-text-primary' : 'border-border text-text-secondary hover:text-text-primary'}`}>
                  {name}
                </button>
              ))}
            </div>
          )}
          {typing && (
            <Input id="conn-models" label={azure || foundry ? 'Deployment name (from the Azure portal)' : 'Model name'}
              value={typed} onChange={(e) => setTyped(e.target.value)} />
          )}
          <Input id="conn-label" label="Name" value={label} placeholder={`My ${NAMES[choice]}`}
            onChange={(e) => setLabel(e.target.value)} />
          {status && <p role={status.ok ? 'status' : 'alert'} className={`text-[13px] ${status.ok ? 'text-success' : 'text-red-600'}`}>{status.text}</p>}
          <div className="flex justify-between gap-2 pt-1">
            <Button type="button" variant="secondary" onClick={find} disabled={Boolean(busy) || !hasKey || (needsEndpoint && !endpoint.trim())}>
              {busy === 'test' ? 'Looking…' : 'Find my models'}
            </Button>
            <Button type="submit" disabled={Boolean(busy) || !hasKey}>{busy === 'save' ? 'Saving…' : 'Save'}</Button>
          </div>
        </form>
      </div>
    </div>
  );
}

import { useState } from 'react';
import { ArrowLeft, ArrowRight, ExternalLink, RotateCw } from 'lucide-react';
import { getHost } from './host.js';

const button = 'rounded-md p-1.5 text-text-muted hover:bg-surface-muted hover:text-text-primary disabled:opacity-40';

export default function BrowserPanel() {
  const [host] = useState(() => getHost()); // one history per session window
  const [address, setAddress] = useState('');
  const [page, setPage] = useState({ url: '', n: 0 });
  const [message, setMessage] = useState('');

  const show = (result) => {
    setMessage(result.ok ? '' : result.message);
    if (!result.ok) return;
    setAddress(result.url);
    setPage((current) => ({ url: result.url, n: current.n + 1 })); // a new frame also reloads
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <form className="flex shrink-0 items-center gap-1 border-b border-border p-1.5"
        onSubmit={(event) => { event.preventDefault(); show(host.open(address)); }}>
        <button type="button" className={button} aria-label="Back" disabled={!page.url} onClick={() => show(host.back())}><ArrowLeft size={14} aria-hidden="true" /></button>
        <button type="button" className={button} aria-label="Forward" disabled={!page.url} onClick={() => show(host.forward())}><ArrowRight size={14} aria-hidden="true" /></button>
        <button type="button" className={button} aria-label="Reload" disabled={!page.url} onClick={() => show(host.reload())}><RotateCw size={14} aria-hidden="true" /></button>
        <input value={address} onChange={(event) => setAddress(event.target.value)} aria-label="Address" placeholder="localhost:3000"
          spellCheck={false} className="h-8 min-w-0 flex-1 rounded-lg border border-border bg-canvas px-2 text-xs text-text-primary" />
        {page.url && (
          <a href={page.url} target="_blank" rel="noopener noreferrer" className={button} aria-label="Open in a new tab" title="Open in a new tab">
            <ExternalLink size={14} aria-hidden="true" />
          </a>
        )}
      </form>
      {message && <p role="alert" className="px-3 py-2 text-xs text-red-600">{message}</p>}
      {page.url
        ? <iframe key={page.n} src={page.url} title="Your app" sandbox="allow-scripts allow-same-origin allow-forms" referrerPolicy="no-referrer" className="min-h-0 w-full flex-1 border-0 bg-white" />
        : <p className="p-3 text-xs text-text-muted">Type the address of an app running on this computer, such as localhost:3000.</p>}
    </div>
  );
}

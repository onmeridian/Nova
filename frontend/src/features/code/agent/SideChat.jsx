import { useState } from 'react';
import { Send } from 'lucide-react';
import { askSide } from '../codeApi';

/** Questions beside the work: it can read the session and its files, never change them. */
export default function SideChat({ sessionId }) {
  const [messages, setMessages] = useState([]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const ask = async (event) => {
    event.preventDefault();
    const question = text.trim();
    if (!question || busy) return;
    setBusy(true);
    setError('');
    setText('');
    setMessages((list) => [...list, { role: 'user', text: question }]);
    try {
      const { answer } = await askSide(sessionId, question, messages);
      setMessages((list) => [...list, { role: 'assistant', text: answer }]);
    } catch (err) {
      setMessages((list) => list.slice(0, -1));
      setText(question);
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto p-3" aria-live="polite">
        {!messages.length && <p className="text-xs text-text-muted">Ask about this session or its files. It only reads, and nothing here goes into the main chat.</p>}
        {messages.map((m, i) => (
          <p key={i} className={`mb-2 whitespace-pre-wrap break-words rounded-lg px-3 py-2 text-xs ${m.role === 'user' ? 'ml-8 bg-primary text-white' : 'mr-4 bg-surface-muted text-text-primary'}`}>{m.text}</p>
        ))}
        {busy && <p className="text-xs text-text-muted">Looking…</p>}
        {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
      </div>
      <form onSubmit={ask} className="flex shrink-0 gap-1.5 border-t border-border p-2">
        <input value={text} onChange={(event) => setText(event.target.value)} aria-label="Side question" placeholder="Ask a side question" maxLength={4000}
          className="h-9 min-w-0 flex-1 rounded-lg border border-border bg-canvas px-2 text-xs text-text-primary" />
        <button type="submit" disabled={busy || !text.trim()} aria-label="Ask" className="h-9 rounded-lg bg-primary px-3 text-white disabled:opacity-60">
          <Send size={14} aria-hidden="true" />
        </button>
      </form>
    </div>
  );
}

import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Plus } from 'lucide-react';
import Button from './Button';
import { withViewTransition } from '../utils/viewTransition';

/** Starts work from a sentence: opens it as a chat, or hands it to the Agent Builder. */
export default function NovaPrompt() {
  const navigate = useNavigate();
  const [text, setText] = useState('');
  const prompt = text.trim();

  const ask = () => withViewTransition(() => navigate('/chats', { state: prompt ? { prompt } : null }));
  const build = () => navigate('/builder', { state: prompt ? { purpose: prompt } : null });

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        ask();
      }}
      className="composer vt-composer p-2"
    >
      <textarea
        rows={2}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            ask();
          }
        }}
        aria-label="Describe what you need"
        placeholder="Compare vendor quotes, summarise a contract, answer IT questions…"
        className="block w-full resize-none bg-transparent px-3 pb-1 pt-2.5 text-base text-text-primary outline-none placeholder:text-text-muted"
      />
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button type="button" variant="ghost" onClick={build}><Plus size={16} /> Build an agent for this</Button>
        <Button type="submit">Ask Nova <ArrowRight size={16} /></Button>
      </div>
    </form>
  );
}

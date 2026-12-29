import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { greetingFor } from '../utils/greeting';

const LAST_KEY = 'nova_last_greeting';

const readLast = () => {
  try { return localStorage.getItem(LAST_KEY) || ''; } catch { return ''; }
};

/** Overview title: greets the person for the time of day, with a different question on each visit. */
export default function Greeting({ id, className = '' }) {
  const { user } = useAuth();
  const [{ hello, question }] = useState(() => greetingFor(user, { last: readLast() }));

  useEffect(() => {
    try { localStorage.setItem(LAST_KEY, question); } catch { /* storage is optional */ }
  }, [question]);

  return (
    <h1 id={id} className={`break-words ${className}`}>
      <span className="block text-text-muted">{hello}</span>
      <span className="block">{question}</span>
    </h1>
  );
}

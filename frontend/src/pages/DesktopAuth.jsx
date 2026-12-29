import { useState } from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import { useAuth } from '../context/AuthContext';
import { apiFetch } from '../services/http';
import { appLink } from '../desktop/desktop';

/** Web page the desktop app opens. Signing the app in always takes a click here. */
export default function DesktopAuth() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');
  const query = new URLSearchParams(location.search);
  const challenge = query.get('challenge');
  const state = query.get('state');

  if (!isAuthenticated) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;

  const approve = async () => {
    setError('');
    try {
      const res = await apiFetch('/api/auth/desktop/code', { method: 'POST', body: JSON.stringify({ challenge }) });
      if (!res.ok) throw new Error('Nova could not create a sign-in code. Start again from the app.');
      window.location.href = appLink((await res.json()).code, state);
      setSent(true);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <main className="flex h-screen flex-col items-center justify-center gap-4 bg-canvas px-6 text-center text-text-primary">
      <NovaMark size={48} />
      <h1 className="text-xl font-semibold">Nova desktop app</h1>
      {!challenge || !state ? <p className="text-sm text-text-secondary">Open this page from the Nova desktop app.</p>
        : sent ? <p className="text-sm text-text-secondary">You can close this tab and return to Nova.</p> : (
          <>
            <p className="max-w-sm text-sm text-text-secondary">Only continue if you just pressed “Sign in” in the app on this computer.</p>
            <button type="button" onClick={approve} className="h-10 rounded-full bg-primary px-6 text-sm font-semibold text-white">Sign in to the Nova desktop app</button>
          </>
        )}
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    </main>
  );
}

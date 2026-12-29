import { useEffect, useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import { useAuth } from '../context/AuthContext';
import { apiGetMe } from '../services/api';
import { API_BASE, setTokens } from '../services/http';
import { exchangeCode, invoke, listen, serverProblem } from './desktop';

/** The app's front door: Nova Code when signed in, otherwise one button that signs in through the browser. */
export default function DesktopHome() {
  const { isAuthenticated, login } = useAuth();
  const navigate = useNavigate();
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => listen('desktop-auth', async ({ code, verifier }) => {
    try {
      const tokens = await exchangeCode(fetch, API_BASE, code, verifier);
      setTokens(tokens.access_token, tokens.refresh_token);
      login(await apiGetMe());
      navigate('/code', { replace: true });
    } catch (err) {
      setWaiting(false);
      setError(err.message);
    }
  }), [login, navigate]);

  if (isAuthenticated) return <Navigate to="/code" replace />;

  const signIn = async () => {
    setError('');
    const problem = await serverProblem(fetch, API_BASE);
    if (problem) return setError(problem);
    try {
      await invoke('begin_sign_in');
      setWaiting(true);
    } catch (err) {
      setError(String(err));
    }
    return undefined;
  };

  return (
    <main className="flex h-screen flex-col items-center justify-center gap-4 bg-canvas px-6 text-center text-text-primary">
      <NovaMark size={48} />
      <h1 className="text-xl font-semibold">Sign in to Nova</h1>
      <p className="max-w-sm text-sm text-text-secondary">
        {waiting ? 'Finish signing in in your browser, then come back here.' : 'Your browser opens so you can sign in. No password is typed into this app.'}
      </p>
      <button type="button" onClick={signIn} className="h-10 rounded-full bg-primary px-6 text-sm font-semibold text-white">
        {waiting ? 'Open the browser again' : 'Sign in with your browser'}
      </button>
      {error && <p role="alert" className="max-w-sm text-sm text-red-600">{error}</p>}
    </main>
  );
}

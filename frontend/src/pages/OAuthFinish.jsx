import { useEffect, useRef, useState } from 'react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import { useAuth } from '../context/AuthContext';
import { apiCompleteMcpOAuth } from '../services/mcp.api';
import { apiCompleteTeamsOAuth } from '../services/agents.api';
import { announceOAuthResult } from '../utils/oauthResult';

const PROVIDERS = {
  mcp: {
    finish: async (values) => {
      const result = await apiCompleteMcpOAuth(values);
      return { message: 'The service is connected.', connectionId: result?.connection?.connection_id };
    },
    home: () => '/integrations',
  },
  teams: {
    finish: async (values) => {
      const result = await apiCompleteTeamsOAuth(values);
      return { message: 'Your agent is connected to Microsoft Teams.', agentId: result?.agent_id };
    },
    home: ({ agentId }) => (agentId ? `/catalog?teams_connected=true&agent_id=${encodeURIComponent(agentId)}` : '/catalog'),
  },
};

/** Where a service's sign-in comes back to. The server connects it only for the person who started. */
export default function OAuthFinish() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  const [values] = useState(() => Object.fromEntries(new URLSearchParams(location.hash.slice(1))));
  const [result, setResult] = useState(null);
  const startedRef = useRef(false);
  const provider = PROVIDERS[values.provider];

  useEffect(() => {
    if (!isAuthenticated || !provider || startedRef.current) return;
    startedRef.current = true;
    window.history.replaceState(window.history.state, '', window.location.pathname);
    provider.finish(values)
      .then((done) => ({ status: 'connected', ...done }))
      .catch((err) => ({ status: 'error', message: err?.message || 'The service could not be connected.' }))
      .then((outcome) => {
        setResult(outcome);
        announceOAuthResult({ provider: values.provider, ...outcome });
        if (outcome.status === 'connected' && window.opener) setTimeout(() => window.close(), 1200);
      });
  }, [isAuthenticated, provider, values]);

  if (!isAuthenticated) return <Navigate to="/login" replace state={{ from: location.pathname + location.hash }} />;

  const failed = !provider || result?.status === 'error';
  const title = failed ? 'Not connected' : result ? 'Connected' : 'Connecting…';
  const message = !provider ? 'Start again from Nova.' : result?.message || 'This takes a few seconds.';

  return (
    <main className="flex h-screen flex-col items-center justify-center gap-4 bg-canvas px-6 text-center text-text-primary">
      <NovaMark size={48} />
      <h1 className="text-xl font-semibold">{title}</h1>
      <p role={failed ? 'alert' : 'status'} className="max-w-sm text-sm text-text-secondary">{message}</p>
      {(failed || result) && (
        <Link to={provider ? provider.home(result || {}) : '/dashboard'} className="text-sm font-medium underline underline-offset-4">Return to Nova</Link>
      )}
    </main>
  );
}

import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation, Link, Navigate } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import NovaMark from '../components/NovaMark';
import Button from '../components/Button';
import { Input } from '../components/FormInputs';
import AuthLayout, { AuthError } from '../layouts/AuthLayout';
import { useAuth } from '../context/AuthContext';
import { returnPath } from '../desktop/desktop';
import { apiLogin, apiSignup, apiGetMe } from '../services/api';
import { DESKTOP_AGENT_ID, DESKTOP_AGENT_NAME, IS_DESKTOP_AGENT } from '../utils/desktopAgent';

export default function Login({ initialSignup = false }) {
  const { login, isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const isSignupPath = initialSignup || location.pathname === '/signup' || new URLSearchParams(location.search).get('mode') === 'signup';

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isSignup, setIsSignup] = useState(isSignupPath);
  const [loading, setLoading] = useState(false);
  const [checkEmail, setCheckEmail] = useState(false);

  useEffect(() => {
    setIsSignup(initialSignup || location.pathname === '/signup' || new URLSearchParams(location.search).get('mode') === 'signup');
    setError('');
  }, [location.pathname, location.search, initialSignup]);

  const handleBack = () => {
    if (isSignup) {
      navigate('/login');
    } else {
      navigate('/');
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!email || !password || (isSignup && !name)) {
      setError('Please fill in all required fields.');
      return;
    }

    setLoading(true);
    try {
      if (isSignup) {
        // 1. Create the account (backend returns message confirmation)
        const created = await apiSignup(name, email, password);
        if (created.status === 'verification_required') {
          setPassword('');
          setCheckEmail(true);
          return;
        }
        // 2. Log in to establish session
        await apiLogin(email, password);
      } else {
        await apiLogin(email, password);
      }

      // Load user profile; fallback if /me is unavailable
      let profile;
      try {
        profile = await apiGetMe();
      } catch {
        profile = { email, name: name || email };
      }
      login(profile);
      navigate(signedInHome);
    } catch (err) {
      setError(err.message || 'Authentication failed. Please verify your credentials.');
    } finally {
      setLoading(false);
    }
  };

  const signedInHome = returnPath(location.state?.from) ?? (IS_DESKTOP_AGENT ? `/chat/${DESKTOP_AGENT_ID}` : '/dashboard');
  if (isAuthenticated) return <Navigate to={signedInHome} replace />;

  if (checkEmail) {
    const toSignIn = () => {
      setCheckEmail(false);
      navigate('/login');
    };
    return (
      <AuthLayout
        title="Check your email"
        description={`If ${email} can be used for a new account, we sent it a link. Open the link to finish creating your account.`}
        onBack={toSignIn}
        backLabel="Back to sign in"
        role="status"
      >
        <Button size="lg" className="w-full" onClick={toSignIn}>Go to sign in</Button>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title={isSignup ? 'Create your account' : 'Sign in to Nova'}
      description={IS_DESKTOP_AGENT
        ? 'Sign in to open your desktop agent.'
        : (isSignup ? 'Build and run agents for your team.' : 'Use your work account to continue.')}
      onBack={handleBack}
      footer={(
        <>
          {isSignup ? 'Already have an account?' : 'New to Nova?'}{' '}
          <Link to={isSignup ? '/login' : '/signup'} className="font-medium text-text-primary underline decoration-border underline-offset-4 hover:decoration-primary">
            {isSignup ? 'Sign in' : 'Create an account'}
          </Link>
        </>
      )}
    >
          <form onSubmit={handleSubmit} className="space-y-5">
            {isSignup && (
              <Input
                label={<>Full name <span className="text-red-500">*</span></>}
                id="name"
                type="text"
                placeholder="Name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="name"
              />
            )}

            <Input
              label={isSignup ? <>Work email <span className="text-red-500">*</span></> : 'Work email'}
              id="email"
              type="email"
              placeholder="you@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
            />

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label htmlFor="password" className="label-text !mb-0">
                  Password{isSignup && <> <span className="text-red-500">*</span></>}
                </label>
                {!isSignup && (
                  <Link to="/forgot-password" className="text-[13px] text-text-secondary transition-colors hover:text-text-primary">
                    Forgot password?
                  </Link>
                )}
              </div>
              <Input
                id="password"
                type="password"
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={isSignup ? "new-password" : "current-password"}
              />
            </div>

            <AuthError>{error}</AuthError>

            <Button 
              type="submit"
              size="lg"
              className="w-full" 
              disabled={loading}
            >
              {loading && <NovaMark size={16} working />}
              <span>{loading ? 'Please wait...' : (isSignup ? 'Create account' : 'Sign in')}</span>
              {!loading && <ArrowRight size={16} />}
            </Button>
          </form>

    </AuthLayout>
  );
}

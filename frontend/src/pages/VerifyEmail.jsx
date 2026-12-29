import React, { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import Button from '../components/Button';
import { Input } from '../components/FormInputs';
import AuthLayout, { AuthError } from '../layouts/AuthLayout';
import { apiVerifyEmail } from '../services/api';

export default function VerifyEmail() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const token = (searchParams.get('token') || '').trim();

  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [linkRejected, setLinkRejected] = useState(false);
  const [done, setDone] = useState(false);

  const toSignIn = () => navigate('/login');

  if (done) {
    return (
      <AuthLayout title="Email confirmed" description="Your account is ready. Sign in to continue." onBack={toSignIn} backLabel="Back to sign in" role="status">
        <Button size="lg" className="w-full" onClick={toSignIn}>Go to sign in</Button>
      </AuthLayout>
    );
  }

  if (!token || linkRejected) {
    return (
      <AuthLayout
        title="Confirmation link unavailable"
        description="This link is incomplete, has expired, or was already used. If you cannot sign in, sign up again to get a new link."
        onBack={toSignIn}
        backLabel="Back to sign in"
        role="alert"
      >
        <div className="space-y-3">
          <Button size="lg" className="w-full" onClick={toSignIn}>Go to sign in</Button>
          <Button size="lg" variant="secondary" className="w-full" onClick={() => navigate('/signup')}>Sign up again</Button>
        </div>
      </AuthLayout>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;
    if (!password) {
      setError('Enter the password you chose at sign-up.');
      return;
    }
    setError('');
    setLoading(true);
    try {
      await apiVerifyEmail(token, password);
      setPassword('');
      setDone(true);
    } catch (err) {
      if (err.status === 400) setLinkRejected(true);
      else setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Confirm your email"
      description="Enter the password you chose at sign-up. If you did not create a Nova account, close this page."
      onBack={toSignIn}
      backLabel="Back to sign in"
    >
      <form onSubmit={handleSubmit} className="space-y-5" noValidate>
        <Input
          label="Password"
          id="verify-password"
          type="password"
          placeholder="••••••••"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            if (error) setError('');
          }}
          autoComplete="current-password"
          autoFocus
        />
        <AuthError>{error}</AuthError>
        <Button type="submit" size="lg" className="w-full" disabled={loading}>
          {loading && <NovaMark size={16} working />}
          <span>{loading ? 'Please wait...' : 'Confirm email'}</span>
        </Button>
      </form>
    </AuthLayout>
  );
}

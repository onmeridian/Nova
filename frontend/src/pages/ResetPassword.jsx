import React, { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import Button from '../components/Button';
import { Input } from '../components/FormInputs';
import AuthLayout, { AuthError } from '../layouts/AuthLayout';
import { apiResetPassword } from '../services/api';

// Mirrors backend ResetPasswordRequest.new_password (min 8, max 72).
const MIN_LEN = 8;
const MAX_LEN = 72;

export default function ResetPassword() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // Backend emails `${FRONTEND_RESET_URL}?token=<token>`. Kept in memory only.
  const token = (searchParams.get('token') || '').trim();

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [linkRejected, setLinkRejected] = useState(false);
  const [done, setDone] = useState(false);

  const toSignIn = () => navigate('/login');

  if (done) {
    return (
      <AuthLayout title="Password updated" description="Your password has been reset. Sign in with your new password." onBack={toSignIn} backLabel="Back to sign in" role="status">
        <Button size="lg" className="w-full" onClick={toSignIn}>Go to sign in</Button>
      </AuthLayout>
    );
  }

  if (!token || linkRejected) {
    return (
      <AuthLayout
        title="Reset link unavailable"
        description={!token
          ? 'This page needs the reset link from your email. Request a new one to continue.'
          : 'This reset link is invalid, has expired, or was already used. Request a new one to continue.'}
        onBack={toSignIn}
        backLabel="Back to sign in"
        role="alert"
      >
        <div className="space-y-3">
          <Button size="lg" className="w-full" onClick={() => navigate('/forgot-password')}>Request a new link</Button>
          <Button size="lg" variant="secondary" className="w-full" onClick={toSignIn}>Back to sign in</Button>
        </div>
      </AuthLayout>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;
    setError('');

    if (password.length < MIN_LEN) {
      setError(`Password must be at least ${MIN_LEN} characters.`);
      return;
    }
    if (password.length > MAX_LEN) {
      setError(`Password must be at most ${MAX_LEN} characters.`);
      return;
    }
    if (password !== confirm) {
      setError('Passwords do not match.');
      return;
    }

    setLoading(true);
    try {
      await apiResetPassword(token, password);
      setPassword('');
      setConfirm('');
      setDone(true);
    } catch (err) {
      if (err.status === 400) {
        // Backend: "The reset link is invalid or has expired." (also used tokens)
        setLinkRejected(true);
      } else {
        setError(err.message || 'Something went wrong. Please try again.');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title="Choose a new password"
      description={`Use ${MIN_LEN}–${MAX_LEN} characters.`}
      onBack={toSignIn}
      backLabel="Back to sign in"
    >
      <form onSubmit={handleSubmit} className="space-y-5" noValidate>
        <Input
          label="New password"
          id="new-password"
          type="password"
          placeholder="••••••••"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            if (error) setError('');
          }}
          autoComplete="new-password"
          autoFocus
          maxLength={MAX_LEN}
        />
        <Input
          label="Confirm new password"
          id="confirm-password"
          type="password"
          placeholder="••••••••"
          value={confirm}
          onChange={(e) => {
            setConfirm(e.target.value);
            if (error) setError('');
          }}
          autoComplete="new-password"
          maxLength={MAX_LEN}
        />

        <AuthError>{error}</AuthError>

        <Button
          type="submit"
          size="lg"
          className="w-full"
          disabled={loading}
        >
          {loading && <NovaMark size={16} working />}
          <span>{loading ? 'Updating...' : 'Reset password'}</span>
        </Button>
      </form>

    </AuthLayout>
  );
}

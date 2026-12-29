import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import NovaMark from '../components/NovaMark';
import Button from '../components/Button';
import { Input } from '../components/FormInputs';
import AuthLayout, { AuthError } from '../layouts/AuthLayout';
import { apiForgotPassword } from '../services/api';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function ForgotPassword() {
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [confirmation, setConfirmation] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;
    setError('');

    const value = email.trim();
    if (!value) {
      setError('Please enter your email address.');
      return;
    }
    if (!EMAIL_PATTERN.test(value)) {
      setError('Please enter a valid email address.');
      return;
    }

    setLoading(true);
    try {
      const data = await apiForgotPassword(value);
      // Backend returns the same generic message whether or not the account
      // exists; show it as-is and do not claim an email was definitely sent.
      setConfirmation(
        data?.message || 'If an account exists for that email, a password-reset link will be sent.'
      );
    } catch (err) {
      setError(err.message || 'Something went wrong. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  if (confirmation) {
    return (
      <AuthLayout title="Check your email" description={confirmation} onBack={() => navigate('/login')} backLabel="Back to sign in" role="status">
        <p className="mb-6 text-sm leading-relaxed text-text-muted">
          The link can only be used once and expires shortly, so use it soon. Check your spam folder if it doesn't arrive.
        </p>
        <Button size="lg" className="w-full" onClick={() => navigate('/login')}>Back to sign in</Button>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Forgot your password?"
      description="Enter your account email and we'll send you a link to choose a new password."
      onBack={() => navigate('/login')}
      backLabel="Back to sign in"
      footer={<>Remembered it?{' '}<Link to="/login" className="font-medium text-text-primary underline decoration-border underline-offset-4 hover:decoration-primary">Sign in</Link></>}
    >
              <form onSubmit={handleSubmit} className="space-y-5" noValidate>
                <Input
                  label="Work email"
                  id="email"
                  type="email"
                  placeholder="you@company.com"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (error) setError('');
                  }}
                  autoComplete="email"
                  autoFocus
                  aria-invalid={Boolean(error)}
                />

                <AuthError>{error}</AuthError>

                <Button
                  type="submit"
                  size="lg"
                  className="w-full"
                  disabled={loading}
                >
                  {loading && <NovaMark size={16} working />}
                  <span>{loading ? 'Sending...' : 'Send reset link'}</span>
                </Button>
              </form>

    </AuthLayout>
  );
}

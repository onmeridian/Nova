import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Button from '../../../components/Button';
import Card from '../../../components/Card';
import { useAuth } from '../../../context/AuthContext';
import { apiLogoutEverywhere } from '../../../services/auth.api';

/** Ends every session, for a lost laptop or a shared computer. */
export default function SessionsCard() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState('idle'); // idle | confirm | working
  const [error, setError] = useState('');

  const signOut = async () => {
    setStep('working');
    setError('');
    try {
      await apiLogoutEverywhere();
      logout();
      navigate('/login');
    } catch (err) {
      setError(err.message);
      setStep('idle');
    }
  };

  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="max-w-md">
          <h2 className="text-lg">Sign out everywhere</h2>
          <p className="mt-1 text-sm text-text-secondary">
            {step === 'idle' ? 'Ends your session on every device, including this one.' : 'You will need to sign in again on every device. Continue?'}
          </p>
        </div>
        {step === 'idle' ? (
          <Button variant="secondary" onClick={() => setStep('confirm')}>Sign out everywhere</Button>
        ) : (
          <div className="flex gap-2">
            <Button variant="secondary" disabled={step === 'working'} onClick={() => setStep('idle')}>Cancel</Button>
            <Button variant="danger" disabled={step === 'working'} onClick={signOut}>{step === 'working' ? 'Signing out…' : 'Sign out'}</Button>
          </div>
        )}
      </div>
      {error && <p role="alert" className="mt-3 text-[13px] text-red-600">{error}</p>}
    </Card>
  );
}

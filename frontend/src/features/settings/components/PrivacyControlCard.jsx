import React from 'react';
import { CheckCircle2, AlertCircle } from 'lucide-react';
import { Input } from '../../../components/FormInputs';
import Button from '../../../components/Button';
import { useChangePassword } from '../hooks/useChangePassword';

/** Password change, backed by POST /api/auth/change-password. */
export default function PrivacyControlCard() {
  const {
    current, setCurrent,
    next, setNext,
    repeat, setRepeat,
    status, message, hint, canSubmit, submit,
  } = useChangePassword();

  const onSubmit = (e) => {
    e.preventDefault();
    submit();
  };

  return (
    <form onSubmit={onSubmit} className="p-6 rounded-2xl bg-surface border border-border">
      <h2 className="text-lg">Password</h2>
      <p className="mb-5 mt-1 text-sm text-text-secondary">Changing it signs you out on your other devices.</p>

      <Input
        label="Current password"
        id="settings-current-password"
        type="password"
        autoComplete="current-password"
        value={current}
        onChange={(e) => setCurrent(e.target.value)}
        placeholder="••••••••"
        className="mb-4"
      />

      <div className="grid sm:grid-cols-2 gap-4">
        <Input
          label="New password"
          id="settings-new-password"
          type="password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          placeholder="••••••••"
        />
        <Input
          label="Repeat new password"
          id="settings-repeat-password"
          type="password"
          autoComplete="new-password"
          value={repeat}
          onChange={(e) => setRepeat(e.target.value)}
          placeholder="••••••••"
        />
      </div>

      {/* Live validation hint (neutral) */}
      {hint && <p className="mt-3 text-xs font-medium text-text-secondary">{hint}</p>}

      {/* Result of the last submit */}
      {status === 'success' && (
        <p className="mt-3 flex items-center gap-2 text-[13px] text-green-700">
          <CheckCircle2 size={14} /> {message}
        </p>
      )}
      {status === 'error' && (
        <p className="mt-3 flex items-center gap-2 text-[13px] text-red-600">
          <AlertCircle size={14} /> {message}
        </p>
      )}

      <Button type="submit" disabled={!canSubmit} className="mt-5">
        {status === 'saving' ? 'Updating…' : 'Update password'}
      </Button>
    </form>
  );
}

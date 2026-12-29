import React, { useState } from 'react';
import Button from '../../../components/Button';
import Card from '../../../components/Card';
import { Input } from '../../../components/FormInputs';
import { AvatarFace, AvatarPicker, useUserAvatar } from '../../../components/UserAvatar';
import { useAuth } from '../../../context/AuthContext';
import { apiUpdateName } from '../../../services/auth.api';

const memberSince = (iso) => {
  const date = new Date(iso || NaN);
  return Number.isNaN(date.getTime()) ? null : date.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
};

/** Avatar and display name. The name is what Nova greets you with. */
export default function ProfileCard() {
  const { user, updateUser } = useAuth();
  const avatar = useUserAvatar(user);
  const [picking, setPicking] = useState(false);
  const [name, setName] = useState(user?.name || '');
  const [state, setState] = useState({ status: 'idle', message: '' });

  const trimmed = name.trim();
  const changed = trimmed !== (user?.name || '');
  const since = memberSince(user?.created_at);

  const save = async (e) => {
    e.preventDefault();
    if (trimmed.length < 2) {
      setState({ status: 'error', message: 'Use at least 2 characters.' });
      return;
    }
    setState({ status: 'saving', message: '' });
    try {
      const saved = await apiUpdateName(trimmed);
      updateUser({ name: saved.name });
      setName(saved.name);
      setState({ status: 'saved', message: 'Name saved.' });
    } catch (err) {
      setState({ status: 'error', message: err.message });
    }
  };

  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-center gap-5">
        <AvatarFace avatar={avatar} name={user?.name} size={72} />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-2xl">{user?.name || 'Your account'}</h2>
          <p className="mt-0.5 truncate text-sm text-text-muted">
            {user?.is_admin ? 'Platform administrator' : 'Member'}{since && ` since ${since}`}
          </p>
        </div>
        <Button variant="secondary" onClick={() => setPicking(true)}>Change avatar</Button>
      </div>

      <form onSubmit={save} className="mt-7 grid gap-5 border-t border-border-subtle pt-6 sm:grid-cols-2">
        <Input label="Display name" id="settings-name" value={name} maxLength={100} autoComplete="name" onChange={(e) => { setName(e.target.value); setState({ status: 'idle', message: '' }); }} />
        <div>
          <p className="label-text">Email</p>
          <p className="break-words py-2 text-sm text-text-secondary">{user?.email || 'Not set'}</p>
        </div>
        <div className="flex items-center gap-3 sm:col-span-2">
          <Button type="submit" disabled={!changed || state.status === 'saving'}>{state.status === 'saving' ? 'Saving…' : 'Save name'}</Button>
          <p role="status" className={`text-[13px] ${state.status === 'error' ? 'text-red-600' : 'text-text-muted'}`}>{state.message}</p>
        </div>
      </form>

      {picking && <AvatarPicker user={user} name={user?.name} onClose={() => setPicking(false)} />}
    </Card>
  );
}

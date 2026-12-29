import React from 'react';
import { Mail, LogOut } from 'lucide-react';
import { AvatarFace, useUserAvatar } from '../../../components/UserAvatar';

/** Identity row: avatar, name, email and Log out. */
export default function ProfileHeader({ user, onLogout }) {
  const name = user?.name || 'Signed in';
  const email = user?.email || '';
  const avatar = useUserAvatar(user);

  return (
    <div className="flex items-center gap-4 p-5 rounded-2xl bg-surface border border-border">
      <AvatarFace avatar={avatar} name={user?.name} size={48} />

      <div className="flex-1 min-w-0">
        <p className="text-base font-bold text-text-primary truncate">{name}</p>
        {email && (
          <p className="flex items-center gap-1.5 text-sm text-text-secondary truncate">
            <Mail size={14} className="shrink-0" />
            <span className="truncate">{email}</span>
          </p>
        )}
      </div>

      <button
        onClick={onLogout}
        className="shrink-0 inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-danger text-white text-sm font-semibold hover:opacity-90 transition-opacity cursor-pointer"
      >
        <LogOut size={16} /> Log Out
      </button>
    </div>
  );
}

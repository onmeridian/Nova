import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronsUpDown, LogOut, Settings, UserRound } from 'lucide-react';
import { AvatarFace } from './UserAvatar';

/** Signed-in identity at the foot of the sidebar, with account actions behind it. */
export default function AccountMenu({ name, email, avatar, collapsed, onChangeAvatar, onLogout }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === 'Escape' && setOpen(false);
    const onPointer = (e) => {
      if (!rootRef.current?.contains(e.target)) setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('pointerdown', onPointer);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('pointerdown', onPointer);
    };
  }, [open]);

  const items = [
    { label: 'Settings', icon: Settings, onClick: () => navigate('/settings') },
    { label: 'Change avatar', icon: UserRound, onClick: onChangeAvatar },
    { label: 'Log out', icon: LogOut, onClick: onLogout },
  ];

  return (
    <div ref={rootRef} className="relative">
      {open && (
        <div role="menu" className="absolute bottom-full left-0 z-40 mb-2 w-56 rounded-xl border border-border bg-surface p-1.5 shadow-lg">
          {items.map(({ label, icon: Icon, onClick }) => (
            <button
              key={label}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                onClick();
              }}
              className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm text-text-primary hover:bg-surface-muted"
            >
              <Icon size={16} className="text-text-muted" />
              {label}
            </button>
          ))}
        </div>
      )}
      <button
        type="button"
        onClick={() => setOpen((shown) => !shown)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Account menu"
        title={collapsed ? name : undefined}
        className={`flex w-full cursor-pointer items-center gap-2.5 rounded-lg p-2 text-left transition-colors hover:bg-surface-muted ${collapsed ? 'justify-center' : ''}`}
      >
        <AvatarFace avatar={avatar} name={name} size={30} />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium text-text-primary">{name}</span>
              <span className="block truncate text-xs text-text-muted">{email}</span>
            </span>
            <ChevronsUpDown size={15} className="shrink-0 text-text-muted" />
          </>
        )}
      </button>
    </div>
  );
}

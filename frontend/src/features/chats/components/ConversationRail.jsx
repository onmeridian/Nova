import React, { useState } from 'react';
import { Plus, MessageSquare, ChevronLeft, Search } from 'lucide-react';
import ChatListItem from './ChatListItem';
import BrandLockup from '../../../components/BrandLockup';
import ChatsLink from '../../../components/ChatsLink';
import ThemeToggle from '../../../components/ThemeToggle';
import RailUserBlock from './RailUserBlock';
import { SkeletonConversationItem } from '../../../components/skeleton';

// Left conversation rail: back-to-dashboard, New Chat, and the Today/Previous
// grouped list. Adapted from Arena's Sidebar.jsx into Playground's light theme.
function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}
function isToday(iso) {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return false;
  return startOfDay(new Date(t)) === startOfDay(new Date());
}

export default function ConversationRail({
  chats,
  activeChatId,
  isLoading,
  pinnedIds = [],
  isLocalHistory = false,
  onNewChat,
  onSelect,
  onRename,
  onDelete,
  onTogglePin,
  className = '',
}) {
  const [query, setQuery] = useState('');
  const term = query.trim().toLowerCase();
  const visible = term
    ? chats.filter((c) => (c.title || 'New Chat').toLowerCase().includes(term))
    : chats;
  const pinnedSet = new Set(pinnedIds);
  const pinned = [];
  const today = [];
  const previous = [];
  // Pinned chats are lifted out of the date groups so they never appear twice.
  for (const c of visible) {
    if (pinnedSet.has(c.id)) pinned.push(c);
    else if (isToday(c.updated_at)) today.push(c);
    else previous.push(c);
  }
  // Within Pinned, keep the user's own order (most recently pinned first)
  // rather than recency — that's the point of pinning.
  pinned.sort((a, b) => pinnedIds.indexOf(a.id) - pinnedIds.indexOf(b.id));

  const renderGroup = (label, items) =>
    items.length > 0 && (
      <div className="mb-4">
        <p className="px-3 mb-1.5 text-xs font-medium text-text-muted">{label}</p>
        <div className="space-y-0.5">
          {items.map((c) => (
            <ChatListItem
              key={c.id}
              chat={c}
              active={c.id === activeChatId}
              pinned={pinnedSet.has(c.id)}
              onSelect={onSelect}
              onRename={onRename}
              onDelete={onDelete}
              onTogglePin={onTogglePin}
            />
          ))}
        </div>
      </div>
    );

  return (
    <aside className={`vt-sidebar w-60 shrink-0 h-full flex-col bg-surface border-r border-border ${className || 'flex'}`}>
      {/* Same place and size as the app sidebar, so the logo stays put */}
      <div className="flex h-14 shrink-0 items-center justify-between pl-4 pr-2">
        {/* on a desktop the main sidebar beside this list already has the logo */}
        <BrandLockup to="/" size="md" className="vt-brand md:!hidden" />
        <span className="text-sm font-semibold max-md:hidden">Chats</span>
        <ThemeToggle />
      </div>
      <div className="px-3 pt-2 md:hidden">
        <ChatsLink to="/dashboard" className="side-link">
          <ChevronLeft size={17} className="shrink-0" /> Overview
        </ChatsLink>
      </div>

      {/* New chat */}
      <div className="p-3 shrink-0">
        <button
          onClick={onNewChat}
          className="w-full flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-text-primary text-canvas text-sm font-medium hover:opacity-85 transition cursor-pointer"
        >
          <Plus size={16} /> New chat
        </button>
      </div>

      {chats.length > 0 && (
        <div className="relative shrink-0 px-3 pb-3">
          <Search size={14} className="pointer-events-none absolute left-6 top-[11px] text-text-muted" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search conversations…"
            aria-label="Search conversations"
            className="input-field !py-2 !pl-9 !text-xs"
          />
        </div>
      )}

      {/* List */}
      <div className="flex-1 overflow-y-auto custom-scrollbar px-2 pb-4">
        {isLoading && chats.length === 0 ? (
          <div className="space-y-1.5 py-2 px-1">
            <SkeletonConversationItem />
            <SkeletonConversationItem />
            <SkeletonConversationItem />
            <SkeletonConversationItem />
            <SkeletonConversationItem />
          </div>
        ) : chats.length === 0 ? (
          <div className="px-3 py-10 text-center">
            <MessageSquare size={28} className="mx-auto text-border mb-2" />
            <p className="text-sm text-text-secondary/70">No conversations yet.</p>
          </div>
        ) : visible.length === 0 ? (
          <p className="px-3 py-8 text-center text-xs text-text-muted">No conversations match “{query}”.</p>
        ) : (
          <>
            {renderGroup('Pinned', pinned)}
            {renderGroup('Today', today)}
            {renderGroup('Previous', previous)}
            {isLocalHistory && (
              <p className="px-3 pt-1 text-[11px] leading-relaxed text-text-secondary/45">
                History and pins are remembered on this device.
              </p>
            )}
          </>
        )}
      </div>

      {/* Signed-in identity → Settings (pinned to the bottom of the rail) */}
      <div className="md:hidden"><RailUserBlock /></div>
    </aside>
  );
}

import React, { useEffect, useRef, useState } from 'react';
import { useLocation, useParams, useNavigate } from 'react-router-dom';
import { AlertTriangle, PanelLeft, Trash2, X } from 'lucide-react';
import { useChats } from './context/ChatsProvider';
import ConversationRail from './components/ConversationRail';
import MessageThread from './components/MessageThread';
import Composer from './components/Composer';
import EmptyState from './components/EmptyState';
import { countUniqueChatFiles } from '../../utils/fileQuotaUtils';

// Orchestrator / route element for /chats and /chats/:chatId. Renders the
// conversation rail + the active thread + composer, and keeps the open chat in
// sync with the URL. Presentational children receive everything via props.
export default function ChatsPage() {
  const { chatId } = useParams();
  const navigate = useNavigate();
  // Text typed on Overview arrives here ready to send
  const startPrompt = useLocation().state?.prompt || '';
  const {
    chats,
    activeChat,
    activeChatId,
    pinnedIds,
    togglePin,
    isLocalHistory,
    isLoadingChats,
    isLoadingActive,
    isSending,
    error,
    openError,
    setError,
    selectChat,
    createChat,
    removeChat,
    renameChat,
    sendMessage,
    stopSending,
    editAndResendLast,
  } = useChats();

  const [input, setInput] = useState(startPrompt);
  const [railOpen, setRailOpen] = useState(false); // small screens only
  const [pendingDeleteChat, setPendingDeleteChat] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isCreating, setIsCreating] = useState(false);

  useEffect(() => {
    setRailOpen(false);
  }, [chatId]);

  useEffect(() => {
    if (!pendingDeleteChat) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !isDeleting) setPendingDeleteChat(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pendingDeleteChat, isDeleting]);

  // URL param is the source of truth for which chat is open. Runs only when the
  // URL changes: a chat that fails to load clears activeChatId, and reacting to
  // that would request the same chat again without end.
  const activeChatIdRef = useRef(activeChatId);
  activeChatIdRef.current = activeChatId;
  useEffect(() => {
    if (chatId && chatId !== activeChatIdRef.current) selectChat(chatId);
  }, [chatId, selectChat]);

  const handleNewChat = async () => {
    const id = await createChat();
    if (id) {
      setInput('');
      navigate(`/chats/${id}`);
    }
  };

  const handleSelect = (id) => {
    if (id !== chatId) navigate(`/chats/${id}`);
  };

  const handleRequestDelete = (chat) => {
    setPendingDeleteChat(chat);
  };

  const handleConfirmDelete = async () => {
    if (!pendingDeleteChat || isDeleting) return;
    const id = pendingDeleteChat.id;
    setIsDeleting(true);
    try {
      // Leave the URL *before* awaiting the removal when the open chat is the one
      // being deleted. Otherwise removeChat's state flush produces one render that
      // still carries the stale :chatId param, and the sync effect above re-fetches
      // the chat we just deleted (a pointless 404 round-trip).
      if (id === chatId) navigate('/chats');
      await removeChat(id);
      setPendingDeleteChat(null);
    } finally {
      setIsDeleting(false);
    }
  };

  // Resolves to false when nothing was sent, so the composer keeps text and files.
  const handleSend = async (text, attachments = []) => {
    let id = startPrompt && !chatId ? null : activeChatId;
    if (!id) {
      // Auto-create a conversation on first send from the empty state.
      setIsCreating(true);
      try {
        id = await createChat();
      } finally {
        setIsCreating(false);
      }
      if (!id) return false;
      navigate(`/chats/${id}`);
    }
    setInput('');
    await sendMessage(text, id, attachments);
    return true;
  };

  const messages = activeChat?.messages || [];
  const showThread = messages.length > 0 || isLoadingActive || isSending;
  const existingChatFileCount = countUniqueChatFiles(messages);

  return (
    <div className="flex h-full w-full overflow-hidden">
      {railOpen && (
        <button
          type="button"
          aria-label="Close conversations"
          onClick={() => setRailOpen(false)}
          className="md:hidden fixed inset-0 z-20 bg-black/70"
        />
      )}
      <ConversationRail
        className={railOpen ? 'flex max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-30' : 'hidden md:flex'}
        chats={chats}
        activeChatId={activeChatId}
        isLoading={isLoadingChats}
        pinnedIds={pinnedIds}
        isLocalHistory={isLocalHistory}
        onNewChat={handleNewChat}
        onSelect={handleSelect}
        onRename={renameChat}
        onDelete={handleRequestDelete}
        onTogglePin={togglePin}
      />

      <main className="chat-stage flex-1 flex flex-col min-w-0 min-h-0 h-full overflow-hidden">
        <div className="md:hidden flex shrink-0 items-center gap-2 border-b border-border bg-surface px-3 py-2">
          <button
            type="button"
            onClick={() => setRailOpen(true)}
            className="rounded-lg p-2 text-text-secondary hover:bg-surface-muted hover:text-text-primary cursor-pointer"
            aria-label="Show conversations"
          >
            <PanelLeft size={18} />
          </button>
          <span className="truncate text-sm font-medium">{activeChat?.title || 'New Chat'}</span>
        </div>
        {(openError || error) && (
          <div role="alert" className="mx-4 mt-4 flex shrink-0 items-center gap-3 rounded-xl border border-danger/25 bg-danger-light px-4 py-3 text-sm text-danger">
            <AlertTriangle size={16} aria-hidden="true" className="shrink-0" />
            <span className="min-w-0 flex-1 break-words">{openError || error}</span>
            {openError ? (
              chatId && <button type="button" onClick={() => selectChat(chatId)} className="shrink-0 font-semibold underline cursor-pointer">Try again</button>
            ) : (
              <button type="button" onClick={() => setError(null)} className="shrink-0 font-semibold underline cursor-pointer">Dismiss</button>
            )}
          </div>
        )}
        {showThread ? (
          <MessageThread
            key={activeChat?.id}
            messages={messages}
            isSending={isSending}
            isLoading={isLoadingActive}
            onEditLast={editAndResendLast}
          />
        ) : (
          <EmptyState onPick={(s) => setInput(s)} />
        )}
        <Composer
          value={input}
          onChange={setInput}
          onSend={handleSend}
          onStop={isSending ? stopSending : null}
          disabled={isSending || isCreating || isLoadingActive || Boolean(chatId && openError)}
          chatId={activeChatId}
          existingChatFileCount={existingChatFileCount}
        />
      </main>

      {pendingDeleteChat && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
          onClick={() => !isDeleting && setPendingDeleteChat(null)}
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-chat-title"
        >
          <div
            className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-danger-light text-danger border border-danger/25">
                  <Trash2 size={18} />
                </div>
                <div>
                  <h2 id="delete-chat-title" className="text-base font-bold text-text-primary">
                    Delete conversation?
                  </h2>
                  <p className="text-xs text-text-muted mt-0.5">This action cannot be undone.</p>
                </div>
              </div>
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setPendingDeleteChat(null)}
                className="rounded-lg p-1.5 text-text-muted hover:bg-surface-muted hover:text-text-primary transition-colors cursor-pointer disabled:opacity-50"
                aria-label="Close"
              >
                <X size={16} />
              </button>
            </div>

            <div className="mt-4 rounded-xl border border-border bg-surface-subtle px-3.5 py-2.5">
              <p className="text-xs text-text-muted">Conversation</p>
              <p className="mt-0.5 truncate text-sm font-medium text-text-primary">
                {pendingDeleteChat.title || 'New Chat'}
              </p>
            </div>

            <div className="mt-5 flex items-center justify-end gap-2.5">
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setPendingDeleteChat(null)}
                className="rounded-xl border border-border bg-surface-subtle px-4 py-2 text-sm font-medium text-text-secondary hover:bg-surface-muted hover:text-text-primary transition-colors cursor-pointer disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={isDeleting}
                onClick={handleConfirmDelete}
                className="rounded-xl bg-danger px-4 py-2 text-sm font-semibold text-white hover:opacity-90 transition-opacity cursor-pointer disabled:opacity-60"
              >
                {isDeleting ? 'Deleting...' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

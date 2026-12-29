import { useState, useCallback, useRef } from 'react';
import { updateArenaChat, generateChatTitle } from '../../../services/chats.api';
import { arenaOpenAIChat } from '../../../services/arena.api';
import { DEFAULT_MODEL, CONTEXT_WINDOW } from '../constants';
import { normalizeMessageAttachments } from '../../../utils/attachmentUtils';

// Text-only send flow, ported from Arena's ChatContext.sendMessage (minus
// image-gen / file analysis / translate — those land in Slice 2). All network
// I/O goes through the shared service layer; the message shape is the backend's
// { role, content } (see Agent-Integration/models/chat.py ChatMessageSchema).
export function useSendMessage({ activeChat, activeChatId, setActiveChat, setChats }) {
  const [isSending, setIsSending] = useState(false);
  const titleGenRef = useRef(new Set()); // chats we've already auto-titled this session
  const abortControllerRef = useRef(null);

  // Move a chat to the top of the list (mirrors the backend's updated_at sort).
  // Restamping updated_at matters as well as reordering: the rail persists to a
  // local index that is re-sorted by updated_at on the next load, so without the
  // new timestamp the order would snap back after a refresh.
  const bumpToTop = useCallback((chatId) => {
    setChats((prev) => {
      const idx = prev.findIndex((c) => c.id === chatId);
      if (idx < 0) return prev; // not in the list
      const stamped = { ...prev[idx], updated_at: new Date().toISOString() };
      return [stamped, ...prev.filter((c) => c.id !== chatId)];
    });
  }, [setChats]);

  const sendMessage = useCallback(async (rawContent, overrideChatId = null, attachments = [], options = {}) => {
    const content = (rawContent || '').trim();
    const chatId = overrideChatId || activeChatId;
    const filesForThisMessage = Array.isArray(attachments) ? [...attachments] : [];
    if ((!content && filesForThisMessage.length === 0) || !chatId || isSending) return null;

    setIsSending(true);
    const { cleanText, attachments: normalizedAtts } = normalizeMessageAttachments(
      content,
      filesForThisMessage.length > 0 ? filesForThisMessage : null
    );
    const finalFiles = normalizedAtts || (filesForThisMessage.length > 0 ? filesForThisMessage : null);
    const fileIdsToSend = (finalFiles || [])
      .map((f) => (typeof f === 'string' ? f : (f.file_id || f.id)))
      .filter(Boolean);

    const userMsg = {
      role: 'user',
      content: cleanText || (finalFiles && finalFiles.length > 0 ? 'Analyze attached document' : ''),
      files: finalFiles,
      attachments: finalFiles,
      timestamp: new Date().toISOString(),
    };

    // Optimistically show the user's message (guarded to the target chat).
    setActiveChat((prev) =>
      prev && prev.id === chatId ? { ...prev, messages: [...(prev.messages || []), userMsg] } : prev
    );

    // Snapshot prior messages BEFORE awaits. Only trust the closure's activeChat
    // if it actually belongs to the target chat (auto-create passes a fresh id).
    const priorMessages = Array.isArray(options?.overridePriorMessages)
      ? options.overridePriorMessages
      : (activeChat && activeChat.id === chatId ? activeChat.messages || [] : []);
    const currentMessages = [...priorMessages, userMsg];

    let userPersisted = false;
    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      // 1. Persist the user message.
      await updateArenaChat(chatId, { message: userMsg });
      userPersisted = true;
      if (controller.signal.aborted) {
        const abortErr = new Error('Request cancelled');
        abortErr.name = 'AbortError';
        throw abortErr;
      }

      // Server owns the system prompt and retrieves authorized attachments.
      const contextMessages = currentMessages
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .slice(-CONTEXT_WINDOW)
        .map(({ role, content }) => ({ role, content: content || ' ' }));

      // 3. Ask the model. /api/openai/chat returns a single { response } (no stream).
      const chatPayload = { messages: contextMessages, model: DEFAULT_MODEL };
      if (fileIdsToSend.length > 0) {
        chatPayload.file_ids = fileIdsToSend;
      } else {
        // Reuse server-owned file IDs only from successful exchanges.
        const recent = priorMessages.slice(-CONTEXT_WINDOW);
        const ids = recent.flatMap((turn, i) => {
          const reply = recent[i + 1];
          if (turn.role !== 'user' || reply?.role !== 'assistant' ||
              /^(Error:|Potential prompt-injection|Output blocked)/i.test(reply.content || '')) return [];
          const files = turn.attachments || turn.files;
          return Array.isArray(files) ? files.map(f => typeof f === 'string' ? f : f?.file_id || f?.id) : [];
        });
        if (ids.some(Boolean)) chatPayload.previous_file_ids = [...new Set(ids.filter(Boolean))].slice(-5);
      }
      const result = await arenaOpenAIChat(chatPayload, { signal: controller.signal });
      const finalContent = (result && result.response) || '';

      // 4. Append + persist the assistant reply.
      const assistantMsg = { role: 'assistant', content: finalContent, timestamp: new Date().toISOString() };
      setActiveChat((prev) =>
        prev && prev.id === chatId ? { ...prev, messages: [...(prev.messages || []), assistantMsg] } : prev
      );
      await updateArenaChat(chatId, { message: assistantMsg });
      bumpToTop(chatId);

      // 5. Auto-title once per chat, after the first real exchange (best-effort).
      if (!titleGenRef.current.has(chatId)) {
        titleGenRef.current.add(chatId);
        try {
          const { title } = await generateChatTitle({ messages: [...currentMessages, assistantMsg] });
          if (title) {
            await updateArenaChat(chatId, { title });
            setActiveChat((prev) => (prev && prev.id === chatId ? { ...prev, title } : prev));
            setChats((prev) => prev.map((c) => (c.id === chatId ? { ...c, title } : c)));
          }
        } catch {
          /* title generation is non-critical — ignore failures */
        }
      }

      return finalContent;
    } catch (e) {
      if (e?.name === 'AbortError' || controller.signal.aborted) {
        let needsDbCleanup = false;
        if (userPersisted) {
          try {
            await updateArenaChat(chatId, { remove_last_count: 1 });
          } catch {
            needsDbCleanup = true;
          }
        }
        setActiveChat((prev) => {
          if (!prev || prev.id !== chatId) return prev;
          const msgs = [...(prev.messages || [])];
          if (msgs.length > 0 && msgs[msgs.length - 1].role === 'user') {
            msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], cancelled: true, needsDbCleanup };
          }
          return { ...prev, messages: msgs };
        });
        return null;
      }
      // Surface the failure as an inline assistant bubble AND persist both
      // user and error turns to MongoDB via PUT /api/chats/{chat_id} so failed
      // turns remain visible on reload.
      const errorMsg = {
        role: 'assistant',
        content: `Error: ${e.message || 'Something went wrong. Please try again.'}`,
        timestamp: new Date().toISOString(),
      };
      setActiveChat((prev) =>
        prev && prev.id === chatId ? { ...prev, messages: [...(prev.messages || []), errorMsg] } : prev
      );
      try {
        if (!userPersisted) {
          await updateArenaChat(chatId, { message: userMsg });
        }
        await updateArenaChat(chatId, { message: errorMsg });
        bumpToTop(chatId);
      } catch {
        /* best-effort persistence — UI still displays the error turn */
      }
      return null;
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      setIsSending(false);
    }
  }, [activeChat, activeChatId, isSending, setActiveChat, setChats, bumpToTop]);

  const stopSending = useCallback(() => {
    abortControllerRef.current?.abort();
  }, []);

  const editAndResendLast = useCallback(async (newContent) => {
    const trimmed = (newContent || '').trim();
    const chatId = activeChat?.id || activeChatId;
    if (!trimmed || !chatId || isSending) return null;

    const msgs = activeChat?.messages || [];
    let lastUserIdx = -1;
    for (let i = msgs.length - 1; i >= 0; i -= 1) {
      if (msgs[i].role === 'user') {
        lastUserIdx = i;
        break;
      }
    }
    if (lastUserIdx < 0) return null;

    const lastUserMsg = msgs[lastUserIdx];
    const removeCount = msgs.length - lastUserIdx;
    if (removeCount < 1 || removeCount > 2) return null;

    const attachments = lastUserMsg.attachments || lastUserMsg.files || [];

    if (!lastUserMsg.cancelled || lastUserMsg.needsDbCleanup) {
      try {
        await updateArenaChat(chatId, { remove_last_count: removeCount });
      } catch (err) {
        setActiveChat((prev) => {
          if (!prev || prev.id !== chatId) return prev;
          const nextMsgs = [...(prev.messages || [])];
          const errorNotice = {
            role: 'assistant',
            content: `Error: Could not remove previous turn before resending (${err?.message || 'Unknown error'}).`,
            timestamp: new Date().toISOString(),
          };
          return { ...prev, messages: [...nextMsgs, errorNotice] };
        });
        return null;
      }
    }

    const baseMessages = msgs.slice(0, lastUserIdx);
    setActiveChat((prev) => (prev && prev.id === chatId ? { ...prev, messages: baseMessages } : prev));
    return await sendMessage(trimmed, chatId, attachments, { overridePriorMessages: baseMessages });
  }, [activeChat, activeChatId, isSending, setActiveChat, sendMessage]);

  return { sendMessage, stopSending, editAndResendLast, isSending };
}

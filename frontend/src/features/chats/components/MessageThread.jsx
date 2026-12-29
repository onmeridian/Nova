import React, { useRef, useEffect } from 'react';
import MessageBubble from './MessageBubble';
import ThinkingLine from '../../../components/ThinkingLine';
import { SkeletonMessage } from '../../../components/skeleton';

// Scrollable message list. Auto-scrolls to the newest message / typing state.
export default function MessageThread({ messages, isSending, isLoading = false, onEditLast = null }) {
  const scrollContainerRef = useRef(null);
  const openedRef = useRef(false);

  let lastUserIdx = -1;
  for (let idx = messages.length - 1; idx >= 0; idx -= 1) {
    if (messages[idx]?.role === 'user') {
      lastUserIdx = idx;
      break;
    }
  }

  useEffect(() => {
    // Scroll only the message container itself so the outer viewport never jumps.
    const el = scrollContainerRef.current;
    if (el) {
      el.scrollTo({ top: el.scrollHeight, behavior: openedRef.current ? 'smooth' : 'auto' });
    }
    openedRef.current = true;
  }, [messages, isSending]);

  if (isLoading && messages.length === 0) {
    return (
      <div className="flex-1 min-h-0 overflow-y-auto custom-scrollbar px-6 py-8">
        <div className="max-w-3xl mx-auto space-y-6">
          <SkeletonMessage sender="user" />
          <SkeletonMessage sender="ai" />
          <SkeletonMessage sender="user" />
          <SkeletonMessage sender="ai" />
        </div>
      </div>
    );
  }

  return (
    <div ref={scrollContainerRef} className="flex-1 min-h-0 overflow-y-auto custom-scrollbar px-6 py-8">
      <div className="thread-in max-w-3xl mx-auto space-y-6">
        {messages.map((m, i) => (
          <MessageBubble
            key={i}
            message={m}
            canEdit={i === lastUserIdx && !isSending}
            onEditResend={onEditLast}
          />
        ))}
        {isSending && <ThinkingLine />}
        <div className="h-2" />
      </div>
    </div>
  );
}

import React, { useRef, useState, useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { Paperclip, FileText, Pencil, Check, X } from 'lucide-react';
import MarkdownMessage from '../../../components/MarkdownMessage';
import CopyButton from '../../../components/CopyButton';
import PublishArtifactModal from '../../../components/PublishArtifactModal';
import { normalizeMessageAttachments } from '../../../utils/attachmentUtils';

// A single message. User text is shown verbatim (whitespace preserved); assistant
// replies render through the shared MarkdownMessage. Styling mirrors the agent
// chat bubbles (pages/Chat.jsx) so the two chat surfaces feel like one product.
export default function MessageBubble({ message, canEdit = false, onEditResend = null }) {
  const { chatId } = useParams();
  const [publishOpen, setPublishOpen] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const contentRef = useRef(null);
  const isUser = message.role === 'user';
  const rawAttachments = message.attachments || message.files || message.metadata?.attachments || null;
  const { cleanText, attachments: normalizedAttachments } = isUser
    ? normalizeMessageAttachments(message.content, rawAttachments)
    : { cleanText: message.content, attachments: rawAttachments };
  const attachments = normalizedAttachments || [];

  useEffect(() => {
    if (!canEdit && isEditing) setIsEditing(false);
  }, [canEdit, isEditing]);

  const startEdit = () => {
    setDraft(cleanText || '');
    setIsEditing(true);
  };

  const cancelEdit = () => {
    setIsEditing(false);
    setDraft('');
  };

  const submitEdit = () => {
    const trimmed = draft.trim();
    if (!trimmed || !onEditResend) return;
    setIsEditing(false);
    onEditResend(trimmed);
  };

  return (
    <div className={`group flex flex-col animate-in fade-in duration-300 ${isUser ? 'items-end' : 'items-start'}`}>
      <div
        className={`min-w-0 text-[15px] leading-relaxed
          ${isUser ? 'msg-user max-w-[85%] whitespace-pre-wrap' : 'msg-ai w-full'}`}
      >
        {isUser && Array.isArray(attachments) && attachments.length > 0 && (
          <div className="mb-3 flex flex-wrap gap-2">
            {attachments.map((att, attIdx) => {
              const name = att.filename || (typeof att === 'string' ? att : 'Attachment');
              const sizeStr = att.size_bytes
                ? att.size_bytes > 1024 * 1024
                  ? `${(att.size_bytes / (1024 * 1024)).toFixed(1)} MB`
                  : `${(att.size_bytes / 1024).toFixed(0)} KB`
                : null;
              return (
                <div
                  key={att.file_id || attIdx}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-surface px-3 py-1.5 text-xs font-medium text-text-primary border border-border backdrop-blur-xs"
                  title={att.file_id || name}
                >
                  <Paperclip size={13} className="shrink-0 text-text-muted" />
                  <span className="truncate max-w-[220px]">{name}</span>
                  {sizeStr && (
                    <span className="text-[11px] text-text-muted font-normal">({sizeStr})</span>
                  )}
                </div>
              );
            })}
          </div>
        )}
        {isEditing ? (
          <div className="min-w-[240px] sm:min-w-[340px]">
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  submitEdit();
                } else if (e.key === 'Escape') {
                  cancelEdit();
                }
              }}
              rows={3}
              autoFocus
              className="w-full resize-y rounded-lg border border-white/25 bg-black/20 p-2 text-sm text-white outline-none focus:border-white/50"
            />
            <div className="mt-2 flex items-center justify-end gap-1.5">
              <button
                type="button"
                onClick={cancelEdit}
                className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium text-white/80 hover:bg-white/10 cursor-pointer"
              >
                <X size={12} /> Cancel
              </button>
              <button
                type="button"
                onClick={submitEdit}
                disabled={!draft.trim()}
                className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 text-xs font-semibold text-primary hover:opacity-90 cursor-pointer disabled:opacity-50"
              >
                <Check size={12} /> Save & Resend
              </button>
            </div>
          </div>
        ) : cleanText ? (
          isUser ? cleanText : (
            <div ref={contentRef}>
              <MarkdownMessage assistantReply content={cleanText} />
            </div>
          )
        ) : null}
        {!isUser && cleanText && (
          <div className="msg-meta mt-1 -ml-1.5 flex items-center gap-1">
            <CopyButton text={cleanText} containerRef={contentRef} />
            <button
              type="button"
              onClick={() => setPublishOpen(true)}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-text-muted hover:text-text-primary hover:bg-surface-muted transition-colors cursor-pointer"
              aria-label="Publish as artifact"
            >
              <FileText size={12} />
              <span>Publish</span>
            </button>
          </div>
        )}
      </div>
      {isUser && !isEditing && (message.cancelled || canEdit) && (
        <div className="mt-1 flex items-center gap-2 px-1">
          {message.cancelled && (
            <span className="rounded-md border border-warning/30 bg-warning-light px-1.5 py-0.5 text-[10px] font-semibold text-warning">
              Stopped
            </span>
          )}
          {canEdit && onEditResend && (
            <button
              type="button"
              onClick={startEdit}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-text-muted hover:bg-surface-muted hover:text-text-primary transition-colors cursor-pointer"
              title="Edit & resend last query"
            >
              <Pencil size={11} /> Edit
            </button>
          )}
        </div>
      )}

      <PublishArtifactModal
        isOpen={publishOpen}
        onClose={() => setPublishOpen(false)}
        initialTitle="Shared Artifact"
        initialContent={cleanText || ''}
        sourceChatId={chatId || null}
      />
    </div>
  );
}

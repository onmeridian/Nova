import React, { useState, useEffect } from 'react';
import { X, Check, Copy, ExternalLink, AlertCircle, Bot, User } from 'lucide-react';
import Button from './Button';
import {
  ARTIFACT_TYPES,
  ARTIFACT_MODES,
  apiCreateArtifact,
  apiCreateAgentArtifact,
  buildArtifactShareLink,
} from '../services/artifacts.api';

export default function PublishArtifactModal({
  isOpen,
  onClose,
  initialTitle = '',
  initialContent = '',
  initialType = 'document',
  sourceChatId = null,
  sourceAgentId = null,
  sourceAgentName = '',
  sourceThreadId = null,
  onCreated = null,
}) {
  const [title, setTitle] = useState(initialTitle);
  const [artifactType, setArtifactType] = useState(initialType);
  const [mode, setMode] = useState('read_only');
  const [language, setLanguage] = useState('');
  const [content, setContent] = useState(initialContent);
  const [changeNote, setChangeNote] = useState('Initial publish');
  const [ownerAsAgent, setOwnerAsAgent] = useState(Boolean(sourceAgentId));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [created, setCreated] = useState(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setTitle(initialTitle);
      setContent(initialContent);
      setArtifactType(initialType || 'document');
      setMode('read_only');
      setLanguage('');
      setChangeNote('Initial publish');
      setOwnerAsAgent(Boolean(sourceAgentId));
      setError('');
      setCreated(null);
      setCopied(false);
    }
  }, [isOpen, initialTitle, initialContent, initialType, sourceAgentId]);

  if (!isOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    if (!title.trim()) {
      setError('Title is required.');
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        title: title.trim(),
        artifact_type: artifactType,
        mode,
        content,
        language: artifactType === 'code' && language.trim() ? language.trim() : null,
        source_chat_id: sourceChatId || null,
        source_agent_id: sourceAgentId || null,
        source_thread_id: sourceThreadId || null,
        change_note: changeNote.trim() || 'Initial publish',
      };

      const result = ownerAsAgent && sourceAgentId
        ? await apiCreateAgentArtifact(sourceAgentId, payload)
        : await apiCreateArtifact(payload);

      setCreated(result);
      if (typeof onCreated === 'function') onCreated(result);
    } catch (err) {
      setError(err.message || 'Failed to publish artifact.');
    } finally {
      setSubmitting(false);
    }
  };

  const shareLink = buildArtifactShareLink(created);

  const handleCopyLink = async () => {
    if (!shareLink) return;
    try {
      await navigator.clipboard.writeText(shareLink);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // clipboard unavailable
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="publish-artifact-title"
        className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl border border-border bg-surface p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4 mb-5">
          <div>
            <h2 id="publish-artifact-title" className="text-lg font-bold text-text-primary">
              {created ? 'Artifact Published' : 'Publish as Artifact'}
            </h2>
            <p className="text-xs text-text-secondary mt-0.5">
              Artifacts have their own link and stay available even if the source chat is deleted.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-muted cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        {created ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-4 text-xs text-emerald-700 dark:text-emerald-300 space-y-1">
              <p className="font-semibold flex items-center gap-1.5">
                <Check size={15} /> Published "{created.title}" ({created.mode === 'editable' ? 'Editable' : 'Read-only'})
              </p>
              <p>
                Owner: <span className="font-semibold">{created.owner_type === 'agent' ? `Agent · ${created.owner_name}` : created.owner_name}</span>
                {' · '}Version {created.current_version}
              </p>
            </div>

            <div>
              <label className="label-text">Independent Share Link</label>
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  readOnly
                  value={shareLink}
                  className="input-field font-mono text-xs flex-1"
                />
                <Button type="button" variant="secondary" size="sm" onClick={handleCopyLink}>
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                  {copied ? 'Copied' : 'Copy'}
                </Button>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" size="sm" onClick={onClose}>
                Done
              </Button>
              <a
                href={`/artifacts/${created.artifact_id}`}
                className="inline-flex items-center gap-1.5 rounded-lg bg-text-primary px-3 py-1.5 text-xs font-semibold text-canvas hover:opacity-85 transition"
              >
                Open Artifact <ExternalLink size={13} />
              </a>
            </div>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="artifact-title" className="label-text">
                Title <span className="text-red-500">*</span>
              </label>
              <input
                id="artifact-title"
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Q4 Revenue Summary"
                className="input-field"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="artifact-type" className="label-text">Type</label>
                <select
                  id="artifact-type"
                  value={artifactType}
                  onChange={(e) => setArtifactType(e.target.value)}
                  className="input-field cursor-pointer"
                >
                  {ARTIFACT_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>{t.label}</option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="artifact-mode" className="label-text">Publish Mode</label>
                <select
                  id="artifact-mode"
                  value={mode}
                  onChange={(e) => setMode(e.target.value)}
                  className="input-field cursor-pointer"
                >
                  {ARTIFACT_MODES.map((m) => (
                    <option key={m.value} value={m.value}>{m.label}</option>
                  ))}
                </select>
              </div>
            </div>

            {artifactType === 'code' && (
              <div>
                <label htmlFor="artifact-lang" className="label-text">Language (optional)</label>
                <input
                  id="artifact-lang"
                  type="text"
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  placeholder="python, javascript, sql..."
                  className="input-field"
                />
              </div>
            )}

            {sourceAgentId && (
              <div className="rounded-xl border border-border bg-surface-subtle p-3">
                <span className="block text-[11px] font-semibold text-text-muted mb-2">
                  Artifact Owner
                </span>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => setOwnerAsAgent(true)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
                      ownerAsAgent
                        ? 'border-primary bg-primary-light text-primary'
                        : 'border-border bg-surface text-text-secondary'
                    }`}
                  >
                    <Bot size={14} /> Agent ({sourceAgentName || sourceAgentId}) — you manage it
                  </button>
                  <button
                    type="button"
                    onClick={() => setOwnerAsAgent(false)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
                      !ownerAsAgent
                        ? 'border-primary bg-primary-light text-primary'
                        : 'border-border bg-surface text-text-secondary'
                    }`}
                  >
                    <User size={14} /> Me
                  </button>
                </div>
              </div>
            )}

            <div>
              <label htmlFor="artifact-content" className="label-text">Content (Markdown, table, or code)</label>
              <textarea
                id="artifact-content"
                rows={8}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="Write or paste your document, report, table, code, or page content..."
                className="input-field font-mono text-xs leading-relaxed"
              />
            </div>

            <div>
              <label htmlFor="artifact-note" className="label-text">Version Note (optional)</label>
              <input
                id="artifact-note"
                type="text"
                value={changeNote}
                onChange={(e) => setChangeNote(e.target.value)}
                placeholder="Initial publish"
                className="input-field text-xs"
              />
            </div>

            {error && (
              <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-medium flex items-center gap-2">
                <AlertCircle size={15} className="shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="secondary" size="sm" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={submitting}>
                {submitting ? 'Publishing...' : 'Publish Artifact'}
              </Button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

import React, { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import {
  ArrowLeft,
  Bot,
  User,
  Lock,
  Pencil,
  Share2,
  Trash2,
  History,
  Copy,
  Check,
  RefreshCw,
  EyeOff,
  Globe,
  AlertCircle,
  Loader2,
  X,
} from 'lucide-react';
import Button from '../components/Button';
import MarkdownMessage from '../components/MarkdownMessage';
import {
  ARTIFACT_TYPES,
  apiGetArtifact,
  apiGetSharedArtifact,
  apiUpdateArtifact,
  apiUpdateArtifactMode,
  apiShareArtifact,
  apiPublishArtifact,
  apiUnpublishArtifact,
  apiDeleteArtifact,
  apiListArtifactVersions,
  buildArtifactShareLink,
} from '../services/artifacts.api';
import { useAuth } from '../context/AuthContext';

export default function ArtifactDetail({ shared = false }) {
  const { artifactId, shareToken } = useParams();
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();

  const [artifact, setArtifact] = useState(null);
  const [versions, setVersions] = useState([]);
  const [versionsError, setVersionsError] = useState('');
  const [selectedVersion, setSelectedVersion] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [actionError, setActionError] = useState('');
  const [statusNotice, setStatusNotice] = useState('');

  // Editing state
  const [editing, setEditing] = useState(false);
  const [draftTitle, setDraftTitle] = useState('');
  const [draftType, setDraftType] = useState('document');
  const [draftLanguage, setDraftLanguage] = useState('');
  const [draftContent, setDraftContent] = useState('');
  const [changeNote, setChangeNote] = useState('');
  const [saving, setSaving] = useState(false);

  // Panels
  const [showHistory, setShowHistory] = useState(false);
  const [showShare, setShowShare] = useState(false);
  const [sharedEmailsText, setSharedEmailsText] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [copiedContent, setCopiedContent] = useState(false);

  const loadArtifact = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const data = shared
        ? await apiGetSharedArtifact(shareToken)
        : await apiGetArtifact(artifactId);
      setArtifact(data);
      setDraftTitle(data.title);
      setDraftType(data.artifact_type);
      setDraftLanguage(data.language || '');
      setDraftContent(data.content);
      setSharedEmailsText((data.shared_with || []).join('\n'));
      setSelectedVersion(null);
    } catch (err) {
      setError(err.message || 'Artifact not found.');
    } finally {
      setLoading(false);
    }
  }, [shared, shareToken, artifactId]);

  const loadVersions = useCallback(async (targetId) => {
    if (!targetId || !isAuthenticated) return;
    setVersionsError('');
    try {
      const list = await apiListArtifactVersions(targetId);
      setVersions(Array.isArray(list) ? list : []);
    } catch (err) {
      setVersionsError(err.message || 'The version history could not be loaded.');
    }
  }, [isAuthenticated]);

  useEffect(() => {
    loadArtifact();
  }, [loadArtifact]);

  useEffect(() => {
    if (showHistory && artifact?.artifact_id) {
      loadVersions(artifact.artifact_id);
    }
  }, [showHistory, artifact?.artifact_id, loadVersions]);

  const flashNotice = (msg) => {
    setStatusNotice(msg);
    setTimeout(() => setStatusNotice(''), 3000);
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!artifact) return;
    setSaving(true);
    setActionError('');
    try {
      const updated = await apiUpdateArtifact(artifact.artifact_id, {
        title: draftTitle.trim(),
        artifact_type: draftType,
        language: draftType === 'code' ? (draftLanguage.trim() || null) : null,
        content: draftContent,
        change_note: changeNote.trim() || undefined,
      });
      setArtifact(updated);
      setEditing(false);
      setChangeNote('');
      setSelectedVersion(null);
      flashNotice(`Saved version v${updated.current_version}.`);
      if (showHistory) loadVersions(updated.artifact_id);
    } catch (err) {
      setActionError(err.message || 'Failed to save changes.');
    } finally {
      setSaving(false);
    }
  };

  // Restoring adds a new version with the old content, so nothing in the history is lost.
  const handleRestore = async (version) => {
    setSaving(true);
    setActionError('');
    try {
      const updated = await apiUpdateArtifact(artifact.artifact_id, {
        title: version.title,
        artifact_type: version.artifact_type,
        language: version.language || null,
        content: version.content,
        change_note: `Restored version v${version.version}`,
      });
      setArtifact(updated);
      setDraftTitle(updated.title);
      setDraftType(updated.artifact_type);
      setDraftLanguage(updated.language || '');
      setDraftContent(updated.content);
      setSelectedVersion(null);
      flashNotice(`Restored v${version.version} as v${updated.current_version}.`);
      if (showHistory) loadVersions(updated.artifact_id);
    } catch (err) {
      setActionError(err.message || 'The version could not be restored.');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleMode = async () => {
    if (!artifact) return;
    setActionError('');
    const nextMode = artifact.mode === 'editable' ? 'read_only' : 'editable';
    try {
      const updated = await apiUpdateArtifactMode(artifact.artifact_id, nextMode);
      setArtifact(updated);
      flashNotice(`Mode changed to ${nextMode === 'editable' ? 'Editable' : 'Read-only'}.`);
    } catch (err) {
      setActionError(err.message || 'Failed to update publish mode.');
    }
  };

  const handleShareSave = async ({ rotateToken = false } = {}) => {
    if (!artifact) return;
    setActionError('');
    const emails = sharedEmailsText
      .split(/[\n,]/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      const updated = await apiShareArtifact(artifact.artifact_id, {
        rotate_token: rotateToken,
        shared_with: emails,
      });
      setArtifact(updated);
      flashNotice(rotateToken ? 'Share link rotated.' : 'Sharing settings updated.');
    } catch (err) {
      setActionError(err.message || 'Failed to update sharing settings.');
    }
  };

  const handleTogglePublish = async () => {
    if (!artifact) return;
    setActionError('');
    try {
      const updated = artifact.status === 'published'
        ? await apiUnpublishArtifact(artifact.artifact_id)
        : await apiPublishArtifact(artifact.artifact_id);
      setArtifact(updated);
      flashNotice(updated.status === 'published' ? 'Artifact published.' : 'Artifact unpublished.');
    } catch (err) {
      setActionError(err.message || 'Failed to change publish status.');
    }
  };

  const handleDelete = async () => {
    if (!artifact) return;
    setActionError('');
    try {
      await apiDeleteArtifact(artifact.artifact_id);
      navigate('/artifacts');
    } catch (err) {
      setActionError(err.message || 'Failed to delete artifact.');
      setConfirmDelete(false);
    }
  };

  const copyShareLink = async () => {
    if (!artifact) return;
    try {
      await navigator.clipboard.writeText(buildArtifactShareLink(artifact));
      setCopiedLink(true);
      setTimeout(() => setCopiedLink(false), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  const copyContent = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedContent(true);
      setTimeout(() => setCopiedContent(false), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  const formatTimestamp = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString();
  };

  if (loading) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center text-text-muted text-sm gap-2">
        <Loader2 size={18} className="animate-spin" /> Loading artifact…
      </div>
    );
  }

  if (error || !artifact) {
    return (
      <div className="max-w-lg mx-auto py-20 px-4 text-center space-y-4">
        <div className="w-12 h-12 rounded-xl bg-red-50 border border-red-200 text-red-600 flex items-center justify-center mx-auto">
          <AlertCircle size={22} />
        </div>
        <h1 className="text-xl font-bold text-text-primary">Artifact unavailable</h1>
        <p className="text-sm text-text-secondary">{error || 'This artifact could not be found or has been unpublished.'}</p>
        {isAuthenticated && (
          <Button variant="secondary" size="sm" onClick={() => navigate('/artifacts')}>
            <ArrowLeft size={14} /> Back to Artifacts
          </Button>
        )}
      </div>
    );
  }

  const displayed = selectedVersion || artifact;
  const shareUrl = buildArtifactShareLink(artifact);

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5">
      {/* Top nav & owner controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          {isAuthenticated ? (
            <Link
              to="/artifacts"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border bg-surface text-text-secondary hover:text-text-primary"
              aria-label="Back to Artifacts"
            >
              <ArrowLeft size={15} />
            </Link>
          ) : null}
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-text-primary truncate">{artifact.title}</h1>
            <div className="flex flex-wrap items-center gap-2 mt-1 text-xs text-text-secondary">
              <span className="rounded-full border border-border bg-surface-subtle px-2 py-0.5 font-mono text-[11px]">
                {artifact.artifact_type}
              </span>
              <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 border text-[11px] font-medium ${
                artifact.mode === 'editable'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                  : 'border-border bg-surface-subtle text-text-secondary'
              }`}>
                {artifact.mode === 'editable' ? <Pencil size={10} /> : <Lock size={10} />}
                {artifact.mode === 'editable' ? 'Editable' : 'Read-only'}
              </span>
              <span className="inline-flex items-center gap-1">
                {artifact.owner_type === 'agent' ? <Bot size={12} className="text-primary" /> : <User size={12} />}
                Owner: <strong className="text-text-primary font-medium">{artifact.owner_name}</strong>
                {artifact.owner_type === 'agent' && ' (Agent)'}
              </span>
              <span className="font-mono text-[11px] text-text-muted">v{artifact.current_version}</span>
              {artifact.status === 'unpublished' && (
                <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] font-medium text-amber-600 dark:text-amber-400">
                  Unpublished
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {artifact.can_edit && !editing && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setSelectedVersion(null);
                setDraftTitle(artifact.title);
                setDraftType(artifact.artifact_type);
                setDraftLanguage(artifact.language || '');
                setDraftContent(artifact.content);
                setEditing(true);
              }}
            >
              <Pencil size={13} /> Edit
            </Button>
          )}

          {isAuthenticated && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setShowHistory((v) => !v)}
            >
              <History size={13} /> History
            </Button>
          )}

          {artifact.can_manage && (
            <>
              <Button size="sm" variant="secondary" onClick={handleToggleMode}>
                {artifact.mode === 'editable' ? <Lock size={13} /> : <Pencil size={13} />}
                {artifact.mode === 'editable' ? 'Make Read-only' : 'Make Editable'}
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setShowShare((v) => !v)}>
                <Share2 size={13} /> Share
              </Button>
              <Button size="sm" variant="secondary" onClick={handleTogglePublish}>
                {artifact.status === 'published' ? <EyeOff size={13} /> : <Globe size={13} />}
                {artifact.status === 'published' ? 'Unpublish' : 'Publish'}
              </Button>
              <Button size="sm" variant="danger" onClick={() => setConfirmDelete(true)}>
                <Trash2 size={13} /> Delete
              </Button>
            </>
          )}
        </div>
      </div>

      {statusNotice && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-700 dark:text-emerald-300 font-medium flex items-center gap-2">
          <Check size={14} /> {statusNotice}
        </div>
      )}

      {actionError && (
        <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-medium flex items-center justify-between gap-2">
          <span className="flex items-center gap-2"><AlertCircle size={14} /> {actionError}</span>
          <button type="button" onClick={() => setActionError('')} className="cursor-pointer"><X size={14} /></button>
        </div>
      )}

      {/* Share panel (owner only) */}
      {showShare && artifact.can_manage && (
        <div className="rounded-2xl border border-border bg-surface p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-text-primary">Share Artifact</h2>
            <button type="button" onClick={() => setShowShare(false)} className="text-text-muted hover:text-text-primary cursor-pointer">
              <X size={16} />
            </button>
          </div>
          <div className="flex items-center gap-2">
            <input type="text" readOnly value={shareUrl} className="input-field font-mono text-xs flex-1" />
            <Button size="sm" variant="secondary" onClick={copyShareLink}>
              {copiedLink ? <Check size={13} /> : <Copy size={13} />}
              {copiedLink ? 'Copied' : 'Copy Link'}
            </Button>
            <Button size="sm" variant="secondary" onClick={() => handleShareSave({ rotateToken: true })} title="Generate a new share link">
              <RefreshCw size={13} /> Rotate
            </Button>
          </div>
          <div>
            <label htmlFor="shared-emails" className="label-text">Shared with (emails, one per line)</label>
            <textarea
              id="shared-emails"
              rows={2}
              value={sharedEmailsText}
              onChange={(e) => setSharedEmailsText(e.target.value)}
              placeholder="teammate@company.com"
              className="input-field text-xs"
            />
            <p className="mt-1.5 text-xs text-text-muted">
              Only these people can find this artifact in Nova{artifact.mode === 'editable' ? ' and edit it' : ''}. Anyone with the share link can read it without signing in.
            </p>
          </div>
          <div className="flex justify-end">
            <Button size="sm" onClick={() => handleShareSave({ rotateToken: false })}>
              Save Sharing Settings
            </Button>
          </div>
        </div>
      )}

      {/* Viewing a historical version banner */}
      {selectedVersion && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 flex items-center justify-between text-xs text-amber-700 dark:text-amber-300">
          <span>
            Viewing version <strong>v{selectedVersion.version}</strong> edited by <strong>{selectedVersion.edited_by_name}</strong> on {formatTimestamp(selectedVersion.created_at)}
          </span>
          <span className="flex items-center gap-3 shrink-0">
            {artifact.can_edit && !editing && (
              <button
                type="button"
                disabled={saving}
                onClick={() => handleRestore(selectedVersion)}
                className="font-semibold underline cursor-pointer disabled:opacity-50"
              >
                Restore this version
              </button>
            )}
            <button
              type="button"
              onClick={() => setSelectedVersion(null)}
              className="font-semibold underline cursor-pointer"
            >
              Back to latest (v{artifact.current_version})
            </button>
          </span>
        </div>
      )}

      {/* Main layout: content + optional version history */}
      <div className={`grid gap-4 ${showHistory ? 'grid-cols-1 lg:grid-cols-12' : 'grid-cols-1'}`}>
        <div className={showHistory ? 'lg:col-span-8' : ''}>
          {editing ? (
            <form onSubmit={handleSaveEdit} className="rounded-2xl border border-border bg-surface p-5 space-y-4">
              <div>
                <label htmlFor="edit-title" className="label-text">Title</label>
                <input
                  id="edit-title"
                  type="text"
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  className="input-field"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="edit-type" className="label-text">Type</label>
                  <select
                    id="edit-type"
                    value={draftType}
                    onChange={(e) => setDraftType(e.target.value)}
                    className="input-field cursor-pointer"
                  >
                    {ARTIFACT_TYPES.map((t) => (
                      <option key={t.value} value={t.value}>{t.label}</option>
                    ))}
                  </select>
                </div>
                {draftType === 'code' && (
                  <div>
                    <label htmlFor="edit-lang" className="label-text">Language</label>
                    <input
                      id="edit-lang"
                      type="text"
                      value={draftLanguage}
                      onChange={(e) => setDraftLanguage(e.target.value)}
                      placeholder="python, javascript..."
                      className="input-field"
                    />
                  </div>
                )}
              </div>

              <div>
                <label htmlFor="edit-content" className="label-text">Content</label>
                <textarea
                  id="edit-content"
                  rows={14}
                  value={draftContent}
                  onChange={(e) => setDraftContent(e.target.value)}
                  className="input-field font-mono text-xs leading-relaxed"
                />
              </div>

              <div>
                <label htmlFor="edit-note" className="label-text">Change note (optional)</label>
                <input
                  id="edit-note"
                  type="text"
                  value={changeNote}
                  onChange={(e) => setChangeNote(e.target.value)}
                  placeholder="Describe what changed"
                  className="input-field text-xs"
                />
              </div>

              <div className="flex justify-end gap-2">
                <Button type="button" variant="secondary" size="sm" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={saving}>
                  {saving ? 'Saving...' : 'Save New Version'}
                </Button>
              </div>
            </form>
          ) : (
            <div className="rounded-2xl border border-border bg-surface p-6 space-y-4">
              <div className="flex items-center justify-between text-xs text-text-muted pb-3 border-b border-border">
                <span>
                  Last edited by <strong className="text-text-primary">{selectedVersion ? selectedVersion.edited_by_name : artifact.last_edited_by_name}</strong>
                  {' · '}{formatTimestamp(selectedVersion ? selectedVersion.created_at : artifact.updated_at)}
                </span>
                <button
                  type="button"
                  onClick={() => copyContent(displayed.content || '')}
                  className="inline-flex items-center gap-1 rounded-md px-2 py-1 hover:bg-surface-muted hover:text-text-primary cursor-pointer"
                >
                  {copiedContent ? <Check size={12} className="text-emerald-500" /> : <Copy size={12} />}
                  {copiedContent ? 'Copied' : 'Copy content'}
                </button>
              </div>

              {displayed.artifact_type === 'code' ? (
                <pre className="overflow-x-auto rounded-xl bg-slate-950 text-slate-100 p-4 text-xs font-mono leading-relaxed">
                  {displayed.language && (
                    <div className="text-[11px] text-slate-400 mb-2">{displayed.language}</div>
                  )}
                  <code>{displayed.content}</code>
                </pre>
              ) : (
                <MarkdownMessage content={displayed.content || '_Empty artifact_'} />
              )}
            </div>
          )}
        </div>

        {showHistory && (
          <aside className="lg:col-span-4 rounded-2xl border border-border bg-surface p-4 space-y-3 h-fit">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-text-primary flex items-center gap-1.5">
                <History size={14} /> Version History
              </h2>
              <button type="button" onClick={() => setShowHistory(false)} className="text-text-muted hover:text-text-primary cursor-pointer">
                <X size={15} />
              </button>
            </div>

            {versionsError ? (
              <p role="alert" className="text-xs text-text-secondary">
                {versionsError}{' '}
                <button
                  type="button"
                  onClick={() => loadVersions(artifact.artifact_id)}
                  className="font-semibold underline cursor-pointer"
                >
                  Try again
                </button>
              </p>
            ) : versions.length === 0 ? (
              <p className="text-xs text-text-muted">No versions found.</p>
            ) : (
              <ul className="space-y-2 max-h-[500px] overflow-y-auto">
                {versions.map((v) => {
                  const isActive = (selectedVersion ? selectedVersion.version : artifact.current_version) === v.version;
                  return (
                    <li key={v.version}>
                      <button
                        type="button"
                        onClick={() => setSelectedVersion(v.version === artifact.current_version ? null : v)}
                        className={`w-full text-left rounded-xl border p-3 text-xs transition-colors cursor-pointer ${
                          isActive
                            ? 'border-primary bg-primary-light/50'
                            : 'border-border bg-surface-subtle/50 hover:border-primary/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="font-mono font-bold text-text-primary">v{v.version}</span>
                          <span className="text-[11px] text-text-muted">{v.edited_by_type === 'agent' ? 'Agent' : 'User'}</span>
                        </div>
                        <p className="font-medium text-text-primary truncate">{v.edited_by_name}</p>
                        {v.change_note && <p className="text-text-secondary line-clamp-2 mt-0.5">{v.change_note}</p>}
                        <p className="text-[11px] text-text-muted mt-1">{formatTimestamp(v.created_at)}</p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </aside>
        )}
      </div>

      {/* Delete Confirmation Modal */}
      {confirmDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-border bg-surface p-6 shadow-2xl space-y-4">
            <h2 className="text-lg font-bold text-text-primary">Delete artifact?</h2>
            <p className="text-sm text-text-secondary">
              This will permanently delete <strong>"{artifact.title}"</strong> and all of its version history.
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setConfirmDelete(false)}>
                Cancel
              </Button>
              <Button variant="danger" size="sm" onClick={handleDelete}>
                Confirm Delete
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

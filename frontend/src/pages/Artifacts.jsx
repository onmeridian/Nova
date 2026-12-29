import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Plus,
  Lock,
  Pencil,
  Copy,
  Check,
  ExternalLink,
  AlertCircle,
  Loader2,
} from 'lucide-react';
import ArtifactThumb from '../components/ArtifactThumb';
import Badge from '../components/Badge';
import Button from '../components/Button';
import EmptyState from '../components/EmptyState';
import FilterChip from '../components/FilterChip';
import PageHeader from '../components/PageHeader';
import SegmentedControl from '../components/SegmentedControl';
import PublishArtifactModal from '../components/PublishArtifactModal';
import {
  ARTIFACT_TYPES,
  apiListArtifacts,
  buildArtifactShareLink,
} from '../services/artifacts.api';

export default function Artifacts() {
  const navigate = useNavigate();
  const [scope, setScope] = useState('mine');
  const [typeFilter, setTypeFilter] = useState('all');
  const [artifacts, setArtifacts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [createType, setCreateType] = useState(null);
  const [copiedId, setCopiedId] = useState(null);

  const loadArtifacts = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const items = await apiListArtifacts({ scope, artifactType: typeFilter });
      setArtifacts(Array.isArray(items) ? items : []);
    } catch (err) {
      setError(err.message || 'Failed to load artifacts.');
    } finally {
      setLoading(false);
    }
  }, [scope, typeFilter]);

  useEffect(() => {
    loadArtifacts();
  }, [loadArtifacts]);

  const handleCopyLink = async (artifact) => {
    try {
      await navigator.clipboard.writeText(buildArtifactShareLink(artifact));
      setCopiedId(artifact.artifact_id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      // clipboard unavailable
    }
  };

  const formatDate = (iso) => {
    if (!iso) return 'Recently';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return 'Recently';
    return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
  };

  return (
    <div className="page">
      <PageHeader
        title="Artifacts"
        description="Documents, reports, tables, code and pages you can share and keep, separate from any chat."
        actions={<Button onClick={() => setCreateType('document')}><Plus size={16} /> New artifact</Button>}
      />

      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          label="Whose artifacts"
          value={scope}
          onChange={setScope}
          options={[{ value: 'mine', label: 'Mine' }, { value: 'shared', label: 'Shared with me' }]}
        />
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by type">
          {[{ value: 'all', label: 'All' }, ...ARTIFACT_TYPES].map((type) => (
            <FilterChip key={type.value} active={typeFilter === type.value} onClick={() => setTypeFilter(type.value)}>
              {type.label}
            </FilterChip>
          ))}
        </div>
      </div>

      {error && (
        <div className="mb-4 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-medium flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="py-20 flex items-center justify-center text-text-muted text-sm gap-2">
          <Loader2 size={18} className="animate-spin" /> Loading artifacts…
        </div>
      ) : artifacts.length === 0 && scope === 'mine' && typeFilter === 'all' ? (
        <section aria-labelledby="first-artifact">
          <h2 id="first-artifact" className="text-lg">Start your first artifact</h2>
          <p className="mb-4 mt-1 text-sm text-text-secondary">Pick a type, or publish any reply from a chat.</p>
          <div className="stagger grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            {ARTIFACT_TYPES.map((type) => (
              <button key={type.value} type="button" onClick={() => setCreateType(type.value)} className="panel nova-card cursor-pointer overflow-hidden text-left">
                <ArtifactThumb type={type.value} />
                <span className="flex items-center justify-between border-t border-border px-4 py-3 text-sm font-medium">{type.label}<Plus size={15} className="text-text-muted" /></span>
              </button>
            ))}
          </div>
        </section>
      ) : artifacts.length === 0 ? (
        <EmptyState
          className="panel"
          title={scope === 'mine' ? 'No artifacts of this type' : 'Nothing shared yet'}
          description={scope === 'mine'
            ? 'Create one here, or publish any reply from a chat.'
            : 'Artifacts published by other people and their agents appear here.'}
          action={scope === 'mine' && <Button onClick={() => setCreateType(typeFilter)}><Plus size={16} /> New artifact</Button>}
        />
      ) : (
        <div className="stagger grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {artifacts.map((artifact) => (
            <article
              key={artifact.artifact_id}
              className="panel nova-card flex flex-col"
            >
              <ArtifactThumb type={artifact.artifact_type} className="rounded-t-2xl border-b border-border" />
              <div className="flex-1 p-4">
                <h3 className="line-clamp-1 text-[15px]" title={artifact.title}>{artifact.title}</h3>
                <p className="mt-0.5 truncate text-[13px] text-text-muted">
                  <span className="capitalize">{artifact.artifact_type}</span> · v{artifact.current_version} · {artifact.owner_name}
                  {artifact.owner_type === 'agent' && ' (agent)'}
                </p>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  <Badge variant={artifact.status === 'published' ? 'success' : 'default'}>
                    {artifact.status === 'published' ? 'Published' : 'Not published'}
                  </Badge>
                  <Badge>
                    {artifact.mode === 'editable' ? <Pencil size={11} /> : <Lock size={11} />}
                    {artifact.mode === 'editable' ? 'Editable' : 'Read-only'}
                  </Badge>
                </div>
              </div>

              <div className="mx-4 flex items-center justify-between gap-2 border-t border-border-subtle py-3">
                <span className="text-[11px] text-text-muted">Updated {formatDate(artifact.updated_at)}</span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => handleCopyLink(artifact)}
                    title="Copy share link"
                    aria-label="Copy share link"
                    className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-border text-text-secondary hover:text-text-primary hover:border-primary/50 cursor-pointer"
                  >
                    {copiedId === artifact.artifact_id ? <Check size={13} className="text-emerald-500" /> : <Copy size={13} />}
                  </button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => navigate(`/artifacts/${artifact.artifact_id}`)}
                  >
                    Open <ExternalLink size={12} />
                  </Button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <PublishArtifactModal
        isOpen={createType !== null}
        initialType={createType || 'document'}
        onClose={() => setCreateType(null)}
        onCreated={() => {
          loadArtifacts();
        }}
      />
    </div>
  );
}

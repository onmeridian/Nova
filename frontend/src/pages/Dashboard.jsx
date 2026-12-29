import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, ArrowUpRight, Blocks, Bot, FileText, MessageSquare, MessagesSquare, Plus, Users, Wrench } from 'lucide-react';
import AgentMark from '../components/AgentMark';
import Button from '../components/Button';
import ChatsLink from '../components/ChatsLink';
import EmptyState from '../components/EmptyState';
import Greeting from '../components/Greeting';
import NovaCompass from '../components/NovaCompass';
import NovaPrompt from '../components/NovaPrompt';
import Pagination from '../components/Pagination';
import StarMap from '../components/StarMap';
import StatCard from '../components/StatCard';
import { useAgent } from '../context/AgentContext';
import { areaLabel } from '../utils/areaLabel';

const AGENTS_PER_PAGE = 6;

const quickActions = [
  { path: '/builder', label: 'Build an agent', hint: 'Describe a job, review the draft', icon: Plus },
  { path: '/chats', label: 'Open chats', hint: 'Ask Nova directly', icon: MessageSquare },
  { path: '/integrations', label: 'Add integrations', hint: 'Connect tools and data', icon: Blocks },
  { path: '/artifacts', label: 'Browse artifacts', hint: 'Published documents and reports', icon: FileText },
];

export default function Dashboard() {
  const navigate = useNavigate();
  const { agents = [], loading, loadError, fetchAgents } = useAgent();
  const [currentPage, setCurrentPage] = useState(1);

  const totalPages = Math.max(1, Math.ceil(agents.length / AGENTS_PER_PAGE));
  const safePage = Math.min(currentPage, totalPages);
  const visibleAgents = agents.slice((safePage - 1) * AGENTS_PER_PAGE, safePage * AGENTS_PER_PAGE);

  // A single star is not much of a map
  const showMap = loading || agents.length > 1;

  const inTeams = (agent) => agent.teams_integration?.status === 'connected';
  const stats = [
    { label: 'Agents', icon: Bot, value: agents.length },
    { label: 'Sub-agents', icon: Users, value: agents.reduce((n, a) => n + (a._blueprint?.crew_roles?.length || 0), 0) },
    { label: 'Tools in use', icon: Wrench, value: new Set(agents.flatMap((a) => a._blueprint?.tools || [])).size },
    { label: 'Connected to Teams', icon: MessagesSquare, value: agents.filter(inTeams).length },
  ];

  return (
    <div className="page">
      <section aria-labelledby="overview-title" className="overview-hero">
        <Greeting id="overview-title" className="text-3xl leading-[1.08] sm:text-4xl xl:text-5xl" />
        <NovaCompass className="overview-compass vt-compass" />
        <div className="overview-prompt"><NovaPrompt /></div>
      </section>

      <div className={`grid gap-3 ${showMap ? 'lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : ''}`}>
        {showMap && (loading ? <div className="skeleton-shimmer hidden min-h-[320px] rounded-2xl sm:block" /> : <StarMap agents={agents} className="hidden sm:flex" />)}
        <div className={`grid grid-cols-2 gap-3 ${showMap ? 'sm:grid-cols-4 lg:grid-cols-2' : 'lg:grid-cols-4'}`}>
          {stats.map((stat) => <StatCard key={stat.label} {...stat} loading={loading} />)}
        </div>
      </div>

      <section aria-labelledby="overview-agents" className="mt-10">
        <div className="mb-4 flex items-center justify-between">
          <h2 id="overview-agents" className="text-lg">Agents</h2>
          <Link to="/catalog" className="flex items-center gap-1 text-[13px] font-medium text-text-secondary hover:text-text-primary">
            View all <ArrowRight size={14} />
          </Link>
        </div>

        {loading ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" role="status" aria-label="Loading agents">
            {[1, 2, 3].map((card) => <div key={card} className="skeleton-shimmer h-40 rounded-2xl" />)}
          </div>
        ) : visibleAgents.length === 0 && loadError ? (
          <EmptyState
            className="panel"
            title="Your agents could not be loaded"
            description={loadError}
            action={<Button onClick={fetchAgents}>Try again</Button>}
          />
        ) : visibleAgents.length === 0 ? (
          <EmptyState
            className="panel"
            title="No agents yet"
            description="Describe a job in plain language and Nova will draft an agent for you to review."
            action={<Button onClick={() => navigate('/builder')}><Plus size={16} /> New agent</Button>}
          />
        ) : (
          <div key={safePage} className="stagger grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {visibleAgents.map((agent) => {
              const tools = (agent._blueprint?.tools || []).length;
              return (
                <Link key={agent.id} to={`/chat/${agent.id}`} className="panel nova-card group flex flex-col p-5">
                  <div className="flex items-center gap-3">
                    <AgentMark name={agent.name} />
                    <div className="min-w-0 flex-1">
                      <h3 className="truncate text-[15px]">{agent.name}</h3>
                      <p className="truncate text-[13px] text-text-muted">{areaLabel(agent.capability)}</p>
                    </div>
                    <ArrowUpRight size={16} className="shrink-0 self-start text-text-muted transition-colors group-hover:text-text-primary" />
                  </div>
                  <p className="mt-4 line-clamp-2 text-sm leading-relaxed text-text-secondary">{agent.purpose || 'No description yet.'}</p>
                  <p className="mt-auto pt-4 text-[13px] text-text-muted">
                    {tools} {tools === 1 ? 'tool' : 'tools'}{inTeams(agent) && ' · In Teams'}
                  </p>
                </Link>
              );
            })}
          </div>
        )}

        {!loading && (
          <Pagination page={safePage} totalItems={agents.length} pageSize={AGENTS_PER_PAGE} onPageChange={setCurrentPage} itemLabel="agents" className="mt-4" />
        )}
      </section>

      <section aria-labelledby="overview-actions" className="mt-10">
        <h2 id="overview-actions" className="mb-4 text-lg">Quick actions</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {quickActions.map(({ path, label, hint, icon: Icon }) => {
            const ActionLink = path === '/chats' ? ChatsLink : Link;
            return (
            <ActionLink key={path} to={path} className="panel nova-card flex flex-col p-5">
              <Icon size={18} className="mb-6 text-text-secondary" />
              <span className="text-[15px] font-medium">{label}</span>
              <span className="mt-0.5 text-[13px] text-text-muted">{hint}</span>
            </ActionLink>
            );
          })}
        </div>
      </section>
    </div>
  );
}

import React from 'react';
import { Link } from 'react-router-dom';
import AgentMark from './AgentMark';
import { useAgent } from '../context/AgentContext';
import { STATUS_LABEL, agentStatus } from '../utils/agentStatus';

const MAX_AGENTS = 4;
const PRIORITY = { attention: 0, running: 1, done: 2 };

/** Shortcuts to agents in the app sidebar. Agents that are busy or waiting come first. */
export default function SidebarAgents({ collapsed }) {
  const { agents = [], chats, agentRuns } = useAgent();
  if (agents.length === 0) return null;

  const shown = agents
    .map((agent) => ({ agent, status: agentStatus(chats?.[agent.id], agentRuns?.[agent.id]) }))
    .sort((a, b) => (PRIORITY[a.status] ?? 3) - (PRIORITY[b.status] ?? 3))
    .slice(0, MAX_AGENTS);

  return (
    <>
      {collapsed ? <div className="mx-2 my-2 border-t border-border" /> : <p className="side-group">Your agents</p>}
      {shown.map(({ agent, status }) => {
        const label = status ? `${agent.name}: ${STATUS_LABEL[status]}` : agent.name;
        return (
          <Link key={agent.id} to={`/chat/${agent.id}`} title={label} aria-label={label} className={`side-link ${collapsed ? 'justify-center' : ''}`}>
            <span className="relative -ml-1 shrink-0">
              <AgentMark name={agent.name} size="xs" />
              {collapsed && status && <span className={`status-dot status-${status} absolute -right-1 -top-1`} />}
            </span>
            {!collapsed && <span className="min-w-0 flex-1 truncate text-[13px]">{agent.name}</span>}
            {!collapsed && status && <span className={`status-dot status-${status}`} />}
          </Link>
        );
      })}
    </>
  );
}

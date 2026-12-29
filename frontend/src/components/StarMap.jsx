import React, { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { AgentStar } from './AgentMark';
import { useAgent } from '../context/AgentContext';
import { STATUS_LABEL, agentStatus } from '../utils/agentStatus';
import { starMap } from '../utils/starMap';

const count = (n, word) => `${n} ${n === 1 ? word : `${word}s`}`;
const readable = (tool) => tool.replace(/[_-]+/g, ' ');

/** Every agent as its own star. Dots around a star are its sub-agents; lines join agents that share a tool. */
export default function StarMap({ agents, className = '' }) {
  const { chats, agentRuns } = useAgent();
  const { stars, links, hidden } = useMemo(() => starMap(agents), [agents]);
  const [activeId, setActiveId] = useState(null);

  const active = stars.find((star) => star.id === activeId);
  const activeLinks = active ? links.filter(({ a, b }) => a === active || b === active) : [];
  const near = new Set(activeLinks.flatMap(({ a, b }) => [a.id, b.id]));

  let caption = links.length ? 'Lines join agents that share a tool.' : 'Dots around a star are its sub-agents.';
  if (hidden > 0) caption += ` Showing ${stars.length} of ${agents.length}.`;
  if (active) {
    const shared = activeLinks.map((link) => `shares ${link.shared.map(readable).join(', ')} with ${(link.a === active ? link.b : link.a).name}`);
    caption = [active.subAgents ? count(active.subAgents, 'sub-agent') : 'Works alone', count(active.tools.length, 'tool'), ...shared].join(' · ');
  }

  return (
    <section aria-labelledby="star-map-title" className={`panel nova-card star-map ${className}`} onMouseLeave={() => setActiveId(null)}>
      <h2 id="star-map-title" className="px-5 pt-5 text-[13px] !font-normal text-text-secondary">Your agents, mapped</h2>
      <div className="star-map-sky" style={{ '--label': `calc(${(156 / Math.max(stars.length - 1, 1)).toFixed(1)}cqw - 6px)` }}>
        <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
          {links.map((link) => (
            <line
              key={`${link.a.id}-${link.b.id}`} x1={link.a.x} y1={link.a.y} x2={link.b.x} y2={link.b.y}
              className="star-line" data-active={activeLinks.includes(link)}
            />
          ))}
        </svg>
        {stars.map((star, i) => {
          const status = agentStatus(chats?.[star.id], agentRuns?.[star.id]);
          return (
            <Link
              key={star.id}
              to={`/chat/${star.id}`}
              className="star-node"
              data-dim={Boolean(active) && star !== active && !near.has(star.id)}
              style={{ left: `${star.x}%`, top: `${star.y}%`, '--i': i }}
              aria-label={`Open ${star.name}${status ? `, ${STATUS_LABEL[status]}` : ''}`}
              onMouseEnter={() => setActiveId(star.id)}
              onFocus={() => setActiveId(star.id)}
              onBlur={() => setActiveId(null)}
            >
              <span className="star-orbit" style={{ '--turn': `${26 + i * 4}s` }}>
                {Array.from({ length: Math.min(star.subAgents, 8) }, (_, n) => (
                  <i key={n} style={{ transform: `rotate(${(n * 360) / Math.min(star.subAgents, 8)}deg) translateY(-24px)` }} />
                ))}
              </span>
              <AgentStar name={star.name} className="h-9 w-9" />
              {status && <span className={`status-dot status-${status} absolute right-1 top-1`} />}
              <span className="star-name">{star.name}</span>
            </Link>
          );
        })}
      </div>
      <p className="truncate border-t border-border-subtle px-5 py-3 text-[13px] text-text-muted" title={caption}>{caption}</p>
    </section>
  );
}

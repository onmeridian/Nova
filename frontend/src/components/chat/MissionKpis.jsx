import React from 'react';
import { Users, CheckCircle2, Activity, Wrench, Zap, Database, Clock } from 'lucide-react';
import ScrollRow from '../ScrollRow';

function Kpi({ label, value, hint, tone = 'idle', progress }) {
  return (
    <div
      data-tone={tone}
      className="stat-card shrink-0 xl:min-w-0"
      title={hint ? `${label}: ${hint}` : label}
    >
      <dt className="truncate">{label}</dt>
      <dd className="truncate">{value}</dd>
      {progress != null && (
        <span className="absolute inset-x-0 bottom-0 h-0.5 bg-surface-muted" aria-hidden="true">
          <span
            className="block h-full bg-primary transition-[width] duration-500"
            style={{ width: `${progress}%` }}
          />
        </span>
      )}
    </div>
  );
}

/** Run telemetry for an agent workspace, laid out as one compact strip. */
export default function MissionKpis({
  subAgents,
  completed,
  running,
  activeRole,
  activeTool,
  toolCount,
  runTokens,
  totalTokens,
  elapsed,
  isRunning,
  isDone,
}) {
  return (
    <ScrollRow
      as="dl"
      id="mission-metrics"
      aria-label="Run metrics"
      wrapperClassName="pb-2"
      className="flex gap-1.5 xl:grid xl:grid-cols-7"
    >
      <Kpi icon={Users} label="Sub-agents" value={subAgents} hint={subAgents ? 'in this crew' : 'single agent'} />
      <Kpi
        icon={CheckCircle2}
        label="Complete"
        value={subAgents ? `${completed}/${subAgents}` : '—'}
        hint={isDone ? 'run finished' : 'crew steps'}
        tone={isDone ? 'done' : 'idle'}
        progress={subAgents ? Math.min(100, Math.round((completed / subAgents) * 100)) : 0}
      />
      <Kpi
        icon={Activity}
        label="Running"
        value={running}
        hint={activeRole || (isRunning ? 'orchestrating' : 'idle')}
        tone={isRunning ? 'live' : 'idle'}
      />
      <Kpi
        icon={Wrench}
        label="Tool running"
        value={activeTool || `0 / ${toolCount}`}
        hint={`${activeTool ? `${activeTool}, ` : ''}${toolCount} ${toolCount === 1 ? 'tool' : 'tools'} assigned`}
        tone={activeTool ? 'live' : 'idle'}
      />
      <Kpi icon={Zap} label="Run tokens" value={runTokens.toLocaleString()} hint="last run" />
      <Kpi icon={Database} label="Total tokens" value={totalTokens.toLocaleString()} hint="all runs" />
      <Kpi icon={Clock} label="Elapsed" value={elapsed} hint="this run" tone={isRunning ? 'live' : 'idle'} />
    </ScrollRow>
  );
}

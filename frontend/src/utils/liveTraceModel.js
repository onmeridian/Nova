/**
 * Accumulates WebSocket trace events into sidebar “live mission trace” state.
 */

// Count configured specialists once, even if they perform several steps.
export function completedCrewRoles(crew, liveRoles, steps = []) {
  const key = role => String(role || '').trim().toLowerCase();
  const finished = new Set([...liveRoles, ...steps.map(step => step?.role)].map(key));
  return crew.map(member => member.role).filter(role => role && finished.has(key(role)));
}

export function initialLiveTrace() {
  return {
    runPhase: 'idle',
    pipeline: null,
    crewSteps: [],
    lastHandoff: null,
    planStepsHint: 0,
    awaitingApproval: false,
    approvalSummary: '',
    approvalPlanSteps: [],
  };
}

/**
 * @param {ReturnType<typeof initialLiveTrace> | null} prev
 * @param {Record<string, unknown>} d parsed WS payload (must include event string)
 */
export function applyLiveTraceEvent(prev, d) {
  const base = prev || { ...initialLiveTrace(), runPhase: 'running' };
  const ev = d && d.event;
  if (!ev) return base;

  switch (ev) {
    case 'planning_start':
      return {
        ...base,
        runPhase: 'running',
        pipeline: { stage: 'planning', label: d.label || 'Architecting flight plan…' },
      };
    case 'planning_complete': {
      const stepCount = Number(d.step_count) || base.planStepsHint;
      const mode = d.mode;
      const isHitl = mode === 'hitl';
      const rawSteps = d.plan_steps;
      const approvalPlanSteps = Array.isArray(rawSteps)
        ? rawSteps.map((p, idx) => ({
            step: Number(p.step) || idx + 1,
            role: String(p.role || ''),
            task: String(p.task || ''),
            tool: String(p.tool || ''),
          }))
        : [];
      return {
        ...base,
        pipeline: null,
        planStepsHint: stepCount,
        awaitingApproval: isHitl,
        approvalSummary: typeof d.label === 'string' ? d.label : '',
        approvalPlanSteps: isHitl ? approvalPlanSteps : [],
        runPhase: isHitl ? 'awaiting_approval' : 'running',
      };
    }
    case 'planning_failed':
      return {
        ...base,
        pipeline: { stage: 'failed', label: d.label || 'Planning issue' },
      };
    case 'compiling_start':
      return {
        ...base,
        runPhase: 'running',
        pipeline: { stage: 'compiling', label: d.label || 'Compiling execution protocol…' },
      };
    case 'compiling_complete':
      return { ...base, pipeline: null };
    case 'validating_start':
      return {
        ...base,
        runPhase: 'running',
        pipeline: { stage: 'validating', label: d.label || 'Quality audit…' },
      };
    case 'validating_complete':
      return { ...base, pipeline: null };
    case 'mission_start':
      return {
        ...base,
        runPhase: 'running',
        pipeline: null,
        planStepsHint: Number(d.plan_steps) || base.planStepsHint,
        awaitingApproval: false,
        approvalSummary: '',
        approvalPlanSteps: [],
      };
    case 'crew_step_start': {
      const stepId = Number(d.step_id);
      const role = d.role || 'Specialist';
      const task = String(d.task_preview || '').trim() || 'Working…';
      const tool = String(d.tool || 'none').toLowerCase();
      const crewSteps = [...base.crewSteps];
      const idx = crewSteps.findIndex((s) => s.stepId === stepId);
      const row = { stepId, role, task, tool, status: 'active' };
      if (idx >= 0) crewSteps[idx] = { ...crewSteps[idx], ...row };
      else crewSteps.push(row);
      return {
        ...base,
        runPhase: 'running',
        pipeline: null,
        crewSteps,
        awaitingApproval: false,
        approvalSummary: '',
        approvalPlanSteps: [],
      };
    }
    case 'crew_step_complete': {
      const stepId = Number(d.step_id);
      const ok = d.ok !== false;
      const crewSteps = base.crewSteps.map((s) =>
        s.stepId === stepId ? { ...s, status: 'done', ok } : s
      );
      return { ...base, crewSteps };
    }
    case 'crew_handoff':
      return {
        ...base,
        lastHandoff: {
          from: d.from_role || '',
          to: d.to_role || '',
          at: Date.now(),
        },
      };
    case 'mission_complete':
      return finalizeLiveTrace({ ...base, runPhase: 'done', pipeline: null });
    default:
      return base;
  }
}

/** Mark run finished and close any stray active steps (WS missed / race). */
export function finalizeLiveTrace(prev) {
  if (!prev) return prev;
  if (prev.runPhase === 'awaiting_approval' || prev.awaitingApproval) {
    return prev;
  }
  const crewSteps = prev.crewSteps.map((s) =>
    s.status === 'active' ? { ...s, status: 'done', ok: s.ok !== false } : s
  );
  return {
    ...prev,
    runPhase: 'done',
    pipeline: null,
    crewSteps,
    awaitingApproval: false,
    approvalSummary: '',
    approvalPlanSteps: [],
  };
}

const roleKey = role => String(role || '').trim().toLowerCase();

export function initialMission() {
  return {
    phase: 'running', // running | waiting (for an approval) | done | failed
    activeRole: null,
    completedRoles: [],
    handoff: null,
    taskPreview: '',
    planSteps: 0,
    pipelinePhase: null,
    pipelineLabel: '',
    sidebarHighlight: null,
  };
}

/** The workflow view's state after one run event. */
export function applyMissionEvent(prev, d) {
  const base = { ...(prev || initialMission()), phase: 'running' };
  switch (d?.event) {
    case 'planning_start':
      return { ...base, pipelinePhase: 'planning', pipelineLabel: d.label || 'Architecting flight plan…', activeRole: null, sidebarHighlight: null };
    case 'planning_complete':
      return { ...base, pipelinePhase: 'planning_done', pipelineLabel: d.label || '', planSteps: Number(d.step_count) || base.planSteps || 0 };
    case 'planning_failed':
      return { ...base, pipelinePhase: 'planning_done', pipelineLabel: d.label || 'Planning encountered an issue' };
    case 'compiling_start':
      return { ...base, pipelinePhase: 'compiling', pipelineLabel: d.label || 'Compiling execution protocol…', activeRole: null };
    case 'compiling_complete':
      return { ...base, pipelinePhase: 'compiling_done', pipelineLabel: d.label || '' };
    case 'validating_start':
      return { ...base, pipelinePhase: 'validating', pipelineLabel: d.label || 'Quality audit…', activeRole: null, sidebarHighlight: '_audit' };
    case 'validating_complete':
      return { ...base, pipelinePhase: 'validating_done', pipelineLabel: '', sidebarHighlight: null };
    case 'mission_start':
      return { ...base, planSteps: Number(d.plan_steps) || 0, pipelinePhase: null, pipelineLabel: '' };
    case 'crew_step_start':
      return { ...base, pipelinePhase: null, pipelineLabel: '', activeRole: d.role, taskPreview: d.task_preview || '', sidebarHighlight: d.role };
    case 'crew_handoff':
      return { ...base, handoff: { from: d.from_role, to: d.to_role, at: Date.now() }, activeRole: d.to_role, sidebarHighlight: d.to_role };
    case 'crew_step_complete': {
      const completedRoles = [...(base.completedRoles || [])];
      if (d.role && !completedRoles.includes(d.role)) completedRoles.push(d.role);
      return { ...base, completedRoles, activeRole: null, sidebarHighlight: null };
    }
    // The steps are done; the answer is still checked, so only the reply itself ends the run.
    case 'mission_complete':
      return { ...base, activeRole: null, sidebarHighlight: null };
    default:
      return prev;
  }
}

/** What one specialist is doing: complete, running, waiting, failed, skipped or queued. */
export function crewRoleStatus(mission, role) {
  const phase = mission?.phase;
  const active = roleKey(mission?.activeRole) === roleKey(role) && Boolean(role);
  const busy = ['planning', 'compiling', 'validating'].includes(mission?.pipelinePhase);
  if (active && phase === 'running' && !busy) return 'running';
  if (active && phase === 'waiting') return 'waiting';
  if (active && phase === 'failed') return 'failed';
  if ((mission?.completedRoles || []).some(done => roleKey(done) === roleKey(role))) return 'complete';
  return phase === 'done' ? 'skipped' : 'queued';
}

/** One line of the activity log for a run event, or null when there is nothing to tell. */
export function traceLogLine(d) {
  const role = d?.role || 'Specialist';
  switch (d?.event) {
    case 'planning_start': return { status: 'processing', text: 'Planning the work' };
    case 'planning_failed': return { status: 'error', text: d.label || 'Planning ran into a problem' };
    case 'mission_start': return Number(d.plan_steps) > 0
      ? { status: 'processing', text: `Running ${d.plan_steps} step${Number(d.plan_steps) === 1 ? '' : 's'}` } : null;
    case 'crew_step_start': return { status: 'processing', text: `${role} started: ${String(d.task_preview || 'working').trim()}` };
    case 'crew_step_complete': return d.ok === false
      ? { status: 'error', text: `${role} finished with a problem` }
      : { status: 'success', text: `${role} finished` };
    case 'crew_handoff': return { status: 'info', text: `${d.from_role} handed over to ${d.to_role}` };
    case 'validating_start': return { status: 'processing', text: 'Checking the answer' };
    default: return null;
  }
}

/** The last finished run, rebuilt from the saved conversation, so a reload doesn't show it as queued. */
export function runFromHistory(messages) {
  const last = (messages || []).findLast(message => message.sender !== 'user');
  const steps = last?.collaboration?.steps;
  if (!Array.isArray(steps) || !steps.length) return null;
  const waiting = Boolean(last.hitl_pending);
  return {
    mission: { ...initialMission(), phase: waiting ? 'waiting' : 'done', planSteps: steps.length,
      completedRoles: [...new Set(steps.map(step => step?.role).filter(Boolean))] },
    trace: { ...initialLiveTrace(), runPhase: 'done', planStepsHint: steps.length,
      crewSteps: steps.map((step, index) => ({ stepId: Number(step?.step) || index + 1, role: step?.role || 'Specialist',
        task: String(step?.task || ''), tool: 'none', status: 'done', ok: true })) },
  };
}

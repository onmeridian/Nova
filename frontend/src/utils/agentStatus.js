import { isPlanApprovalMessage } from './planApprovalUtils';

export const STATUS_LABEL = { attention: 'Needs your input', running: 'Working', done: 'Finished' };

/** What an agent is doing, for the dot beside its name. Null when there is nothing to report. */
export function agentStatus(messages = [], run = null) {
  const last = messages[messages.length - 1];
  if (last?.sender === 'ai' && (last.hitl_pending || last.tool_execution_id || isPlanApprovalMessage(last))) {
    return 'attention';
  }
  return run || null;
}

import test from 'node:test';
import assert from 'node:assert/strict';
import { completedCrewRoles, applyLiveTraceEvent, initialLiveTrace } from '../src/utils/liveTraceModel.js';

test('recover completed specialists from final steps without counting unused roles', () => {
  const crew = [{ role: 'Research' }, { role: 'Writer' }];
  const steps = [{ role: ' research ' }, { role: 'Research' }, { role: 'System' }];
  assert.deepEqual(completedCrewRoles(crew, [], steps), ['Research']);
  assert.deepEqual(completedCrewRoles(crew, ['Writer'], steps), ['Research', 'Writer']);
  assert.deepEqual(completedCrewRoles(crew, [], []), []);
});

test('live specialist and tool remain active only during the step', () => {
  const event = { step_id: 1, role: 'Research', tool: 'web_search' };
  const live = applyLiveTraceEvent(initialLiveTrace(), { ...event, event: 'crew_step_start' });
  assert.equal(live.crewSteps.find(s => s.status === 'active').tool, 'web_search');
  const done = applyLiveTraceEvent(live, { ...event, event: 'crew_step_complete', ok: true });
  assert.equal(done.crewSteps.some(s => s.status === 'active'), false);
});

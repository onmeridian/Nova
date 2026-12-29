export const MAX_STARS = 10;

function jitter(text) {
  let h = 7;
  for (const char of text) h = (h * 31 + char.codePointAt(0)) % 9973;
  return (h % 101) / 100;
}

const toolName = (tool) => (typeof tool === 'string' ? tool : tool?.name || tool?.capability_id || '');

/** Places agents as stars (percent of the map) and joins the ones that share a tool. */
export function starMap(agents) {
  const shown = agents.slice(0, MAX_STARS);
  const stars = shown.map((agent, i) => ({
    id: agent.id,
    name: agent.name,
    x: shown.length > 1 ? 11 + (78 * i) / (shown.length - 1) : 50,
    // Neighbours sit in different bands, so their names never collide
    y: (i % 2 ? 60 : 20) + jitter(agent.name || '') * 14,
    subAgents: agent._blueprint?.crew_roles?.length || 0,
    tools: [...new Set((agent._blueprint?.tools || []).map(toolName).filter(Boolean))],
  }));

  const links = [];
  stars.forEach((a, i) => stars.slice(i + 1).forEach((b) => {
    const shared = a.tools.filter((tool) => b.tools.includes(tool));
    if (shared.length) links.push({ a, b, shared });
  }));
  return { stars, links, hidden: agents.length - shown.length };
}

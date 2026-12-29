/** The same tool can come from the catalog (one entry per version) and from the agent's saved copy. */
export const toolId = (tool) =>
  (typeof tool === 'string' ? tool : tool?.capability_id || tool?.tool_id || tool?.id || tool?.name) || '';

/** Keeps the first entry of each tool; the catalog lists the newest version first. */
export function uniqueTools(tools, idOf = toolId) {
  const seen = new Set();
  return (tools || []).filter((tool) => {
    const id = idOf(tool);
    if (!id || seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

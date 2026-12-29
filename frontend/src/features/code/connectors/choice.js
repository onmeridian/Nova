// Which connectors a session has switched on.

export const toggled = (chosen, id) => (chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id]);

export const usableCount = (connectors, chosen) => connectors.filter((c) => c.tools > 0 && chosen.includes(c.id)).length;

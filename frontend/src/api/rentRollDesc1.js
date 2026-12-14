import client from "./client";
export const rentRollDesc1Api = {
  getMapping: (dealId) => client.get(`/deals/${dealId}/rent-roll/desc1-mapping`),
  // REPLACE semantics on the backend: `mapping` must be the COMPLETE map of
  // every code the caller knows about, not just the one changed — an omitted
  // code is cleared server-side. Callers of this must always send the full map.
  saveMapping: (dealId, mapping) => client.put(`/deals/${dealId}/rent-roll/desc1-mapping`, { mapping }),
  getExportBlocks: (dealId) => client.get(`/deals/${dealId}/rent-roll/export-blocks`),
  // RW4: explicitly re-invoke the Claude-backed suggester for gaps the
  // offline heuristic could not place. The ordinary `getMapping` GET never
  // calls Claude on its own — it only ever serves what's already cached.
  refreshAiSuggestions: (dealId) => client.post(`/deals/${dealId}/rent-roll/desc1-suggestions/refresh`)
};

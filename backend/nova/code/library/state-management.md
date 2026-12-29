---
name: state-management
group: Frontend
description: Decide where UI state should live
---
Classify it: server data, URL, form, local view or shared app state. Keep it as close to its use as possible.
Use the URL for what should survive reload or be shared. Add a global store only when local state and context are not enough, and say why.

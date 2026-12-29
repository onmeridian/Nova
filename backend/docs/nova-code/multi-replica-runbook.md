# Running Nova on several backend copies

Slice 7a made Nova Code and Nova's in-process state work across backend copies through Redis. Slice 7b
moved what each copy wrote to its own disk into shared storage. Nothing scales by itself: `deploy.ps1`
applies `aks/backend-deployment.yaml` (1 replica) on every deploy, and the files in `aks/scale/` are applied
by hand, in the order below (sections 1–7).

## What Redis holds

| Prefix | What | Kept for |
|---|---|---|
| `novacode:s:{session}:*` | live session events, replay buffer, who is connected, the turn lock | 24 h (presence 15 s, turn lock 30 s, renewed) |
| `novacode:u:{user}:open` | open sessions per person (cap 20) | 24 h |
| `novacode:usage:{user}:{day}` | tokens used per UTC day | 48 h |
| `nova:trace:{user}:{trace}` | live trace events (pub/sub, nothing stored) | — |
| `nova:run:` / `nova:cancel:` | running agent runs and Stop requests | 6 h / 1 h |
| `nova:msflow:{id}` | pending Microsoft consent flows | flow life + 2 min |
| `nova:rl:{key}` | rate-limit windows (Redis server time) | window + 1 s |
| `nova:startup` | one copy at a time runs start-up jobs | 5 min |

Losing Redis data loses nothing permanent: sessions and turns are in Cosmos DB and are restored from there.

## 1. Azure Cache for Redis

1. Create **Azure Cache for Redis**, tier **Standard C1** (two nodes with failover), in the cluster's region.
2. Turn off the non-TLS port. Clients use TLS on **port 6380**.
3. Copy an access key. The URL is `rediss://:<access-key>@<name>.redis.cache.windows.net:6380/0`
   (note `rediss`, two s).
4. Allow the AKS subnet in the cache's networking (private endpoint preferred).

## 2. The secret

```powershell
kubectl create secret generic nova-redis --from-literal=url="rediss://:<access-key>@<name>.redis.cache.windows.net:6380/0"
```

`aks/backend-deployment.yaml` reads `REDIS_URL` from this secret (`optional: true`). Restart the backend
(`kubectl rollout restart deployment/<backend>`) after creating or changing it. Without the secret the
backend runs exactly as before.

## 3. Front Door (for the domain)

- **Azure Front Door Premium** in front of the ingress, with **WebSockets** on (Nova Code and live traces
  use them).
- Origin idle timeout **at least 4 minutes**. The Nova Code protocol pings every 25 s, so anything above
  that works, but 4 minutes leaves room.
- A **managed certificate** and the **DNS** CNAME for the chosen domain; route `/api/*` and the WebSocket
  paths (`/api/code/ws/*`, `/api/ws/trace/*`) to the backend origin.
- No session affinity is needed: any copy can serve any socket.

## 4. Check it works

1. With the secret in place and replicas still 1: `GET /api/code/health` returns `{"redis": "ok"}`.
2. Two copies (in a test namespace, or locally: two backends on 5050 and 5051 with the same `REDIS_URL`):
   open a Nova Code session on one, connect the folder's driver to the other, run a turn that reads and
   edits a file, approve the edit on the page, press Stop on a long command, and check the usage line.
3. Start a Nova agent run on one copy with its trace page on the other: progress shows live, and Stop on
   either copy ends it.

## 5. Shared files (Blob)

Page text, SQL agent databases and generated outputs go to the backend's existing Blob container
(`BLOB_CONNECTION_STRING`, `CONTAINER_NAME`) under `nova-shared/` (`pages/`, `sqldb/`, `outputs/`). Teams
uploads go to `agent-attachments/`, like agent uploads. Nothing new to create.

## 6. Document search server (Chroma)

```powershell
kubectl apply -f aks/scale/chroma.yaml -n ai-team
kubectl rollout status statefulset/nova-chroma -n ai-team
```

One pod with a 20 Gi disk (`managed-csi`), reachable only from backend pods (NetworkPolicy; Chroma 1.1
checks no tokens). `CHROMA_TOKEN` (secret `nova-chroma`, key `token`, optional) is only sent if a proxy in
front of it needs one. While it restarts, search is unavailable; backends retry every 30 s.

## 7. Turn it on, move data, raise replicas

1. `kubectl apply -f aks/scale/nova-scale-configmap.yaml -n ai-team` and restart the backend
   (`kubectl rollout restart deployment/agentframework-backend -n ai-team`). It now uses Blob and Chroma.
2. Data from before: today's pods have no disk, so what they held is lost on each restart anyway. Re-index
   documents from their originals (`POST /api/agents/files/{id}/reindex`) and ask people to upload SQL data
   again. Data on a machine or App Service disk (at rest, backend stopped) moves with
   `python scripts/migrate_shared_storage.py --dry-run`, then without `--dry-run` (same environment
   variables as the backend). It is safe to run twice.
3. `kubectl apply -f aks/scale/backend-pdb.yaml -f aks/scale/backend-hpa.yaml -n ai-team`: 2–6 copies at
   70 % CPU. From then on `deploy.ps1` applies the live replica count instead of the file's 1, so a deploy
   never scales down.
4. Check: upload a document through the site, then ask about it several times (requests land on
   different copies); upload a CSV to the SQL agent and query it; `kubectl get hpa -n ai-team`.

**Roll back:** `kubectl delete hpa agentframework-backend -n ai-team`,
`kubectl scale deployment/agentframework-backend --replicas=1 -n ai-team`, then delete the `nova-scale`
ConfigMap and restart: the backend goes back to its local folders (data written to Blob and Chroma stays
there for next time).

## Shared storage or Chroma down

- Blob unreachable: uploads and SQL queries fail with their usual errors; `/health` is unaffected.
- Chroma unreachable: document search answers without retrieved passages; every backend retries every 30 s.
- Indexing jobs that were interrupted are picked up by any copy within a minute (every copy sweeps; the
  claim in the database keeps each job on one copy; a running job renews its claim every 5 minutes).

## Redis down

- `GET /api/code/health` returns `{"redis": "down"}` (`/health` does not check Redis, so pods stay up).
- New Nova Code sessions and sockets get **"Live sessions are unavailable right now."** (HTTP 503 / close
  code 1013); a turn already running ends with the same message. Pages reconnect by themselves when Redis
  is back; backends need no restart.
- Nova keeps working on each copy: rate limits fall back to per-copy limits (a warning at most once a
  minute), live traces and Stop work only within the copy that runs the agent, start-up jobs run without
  the lock.
- Each backend notices an outage on its first failed call and then skips Redis for 5 s at a time
  (short timeouts, no retries), so requests are not held up while Redis is gone.
- Redis restarted **without its data**: open pages and drivers reconnect within about 10 s and their
  sessions are restored from the store; events keep counting above the old numbers.
- Check the cache in the Azure portal (Diagnose and solve problems), then the secret and network rules.

## Models

- `NOVA_MODELS` adds company models for all of Nova: comma-separated `label=deployment` (Azure OpenAI) or
  `provider:label=model`. Set it the same on every copy, or people see different lists on different requests.
- `CREDENTIAL_ENCRYPTION_KEY` encrypts people's own model keys. Every copy needs the same value, and it must be
  backed up: if it is lost or changed, saved keys can't be read and everyone has to enter theirs again.
- Admins set the rules in Settings → Models: whether people may bring their own key, which providers, and which
  company models are blocked. A blocked model is refused everywhere, including old chats and Teams.
- Pasted screenshots are kept with the shared files (`nova-shared/codeimg/` in Blob) and are not deleted with
  their session; remove old ones with a Blob lifecycle rule if storage matters.

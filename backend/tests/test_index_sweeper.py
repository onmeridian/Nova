"""Every copy sweeps the indexing queue; the atomic claim keeps each job on one copy."""

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from nova.files import jobs, store


def _matches(doc, flt):
    for field, cond in flt.items():
        if field == "$or":
            if not any(_matches(doc, sub) for sub in cond):
                return False
            continue
        value = doc.get(field)
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$ne" and value == arg:
                    return False
                if op == "$lt" and not (value is not None and value < arg):
                    return False
        elif value != cond:
            return False
    return True


class FakeCollection:
    """Just enough of an async Mongo collection for the attachment index queries."""

    def __init__(self, docs):
        self.docs = {d["_id"]: dict(d) for d in docs}

    async def update_one(self, flt, update):
        await asyncio.sleep(0)  # let concurrent claims interleave
        for doc in self.docs.values():
            if _matches(doc, flt):
                doc.update(update["$set"])
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    async def find_one(self, flt, *args, **kwargs):
        return next((dict(d) for d in self.docs.values() if _matches(d, flt)), None)

    def find(self, flt, projection=None):
        found = [dict(d) for d in self.docs.values() if _matches(d, flt)]

        class Cursor:
            def limit(self, n):
                self.items = found[:n]
                return self

            def __aiter__(self):
                self._it = iter(self.items)
                return self

            async def __anext__(self):
                try:
                    return next(self._it)
                except StopIteration:
                    raise StopAsyncIteration from None

        return Cursor()


def now():
    return datetime.now(timezone.utc)


class SweeperTests(unittest.IsolatedAsyncioTestCase):
    def use(self, docs):
        self.coll = FakeCollection(docs)
        patcher = mock.patch.object(store, "_collection", lambda: self.coll)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def run_sweep_and_wait(self):
        started = []

        async def fake_index(file_id, user_id):
            started.append(file_id)
            return {}

        with mock.patch.object(jobs, "index_attachment", fake_index):
            await jobs.sweep_once()
            await asyncio.gather(*list(jobs._tasks))
        return started

    async def test_sweep_picks_up_a_stuck_job(self):
        self.use([{"_id": "f1", "file_id": "f1", "user_id": "u", "index_status": "processing",
                   "index_started_at": now() - timedelta(minutes=31)}])
        self.assertEqual(await self.run_sweep_and_wait(), ["f1"])

    async def test_sweep_leaves_fresh_queued_jobs(self):
        self.use([{"_id": "new", "file_id": "new", "user_id": "u", "index_status": "queued",
                   "index_queued_at": now() - timedelta(seconds=10)},
                  {"_id": "old", "file_id": "old", "user_id": "u", "index_status": "queued",
                   "index_queued_at": now() - timedelta(minutes=3)}])
        self.assertEqual(await self.run_sweep_and_wait(), ["old"])

    async def test_two_sweepers_run_a_stuck_job_once(self):
        self.use([{"_id": "f1", "file_id": "f1", "user_id": "u", "index_status": "processing",
                   "index_started_at": now() - timedelta(minutes=31), "kind": "nope"}])
        claimed = []
        real_claim = store.AttachmentStore.claim_for_indexing

        async def counting_claim(*args, **kwargs):
            record = await real_claim(*args, **kwargs)
            if record is not None:
                claimed.append(args[0])
            return record

        with mock.patch.object(store.AttachmentStore, "claim_for_indexing", counting_claim), \
                mock.patch.object(jobs.AttachmentStore, "claim_for_indexing", counting_claim):
            # two copies: each has its own task set
            await asyncio.gather(jobs.sweep_once(), jobs.sweep_once(running=set()))
            await asyncio.gather(*list(jobs._tasks))
        self.assertEqual(claimed, ["f1"])

    async def test_sweeper_starts_and_stops(self):
        self.use([])
        with mock.patch.object(jobs, "SWEEP_SECONDS", 0.01):
            jobs.start_sweeper()
            await asyncio.sleep(0.05)
            self.assertIsNotNone(jobs._sweeper)
            await jobs.stop_sweeper()
        self.assertIsNone(jobs._sweeper)

    async def test_running_job_keeps_its_claim_fresh(self):
        self.use([{"_id": "f1", "file_id": "f1", "user_id": "u", "index_status": "processing",
                   "index_started_at": now() - timedelta(minutes=10)}])
        stamps = []
        real_update = store.AttachmentStore.update_index_state

        async def record(file_id, user_id, **fields):
            if "index_started_at" in fields:
                stamps.append(fields["index_started_at"])
            return await real_update(file_id, user_id, **fields)

        async def slow_index(file_id, user_id):
            await asyncio.sleep(0.3)
            return {}

        with mock.patch.object(jobs, "CLAIM_REFRESH_SECONDS", 0.05), \
                mock.patch.object(jobs, "index_attachment", slow_index), \
                mock.patch.object(jobs.AttachmentStore, "update_index_state", record):
            await jobs._run("f1", "u")
        self.assertGreaterEqual(len(stamps), 2)

    async def test_finished_job_is_not_claimed_again(self):
        # copy A's task waited behind its semaphore while copy B indexed the file
        self.use([{"_id": "f1", "file_id": "f1", "user_id": "u", "index_status": "ready",
                   "index_started_at": now() - timedelta(minutes=1)}])
        stale = now() - timedelta(minutes=30)
        self.assertIsNone(await store.AttachmentStore.claim_for_indexing("f1", "u", stale))
        self.assertEqual(self.coll.docs["f1"]["index_status"], "ready")

    async def test_shutdown_leaves_jobs_another_copy_is_running(self):
        started = now() - timedelta(minutes=1)
        self.use([{"_id": "f1", "file_id": "f1", "user_id": "u", "index_status": "processing",
                   "index_started_at": started}])
        with mock.patch.object(jobs, "_semaphore", asyncio.Semaphore(0)):  # this copy's task never gets a slot
            jobs._spawn("f1", "u")
            await asyncio.sleep(0)
            await jobs.shutdown(timeout=1)
        self.assertEqual(self.coll.docs["f1"]["index_status"], "processing")
        self.assertEqual(self.coll.docs["f1"]["index_started_at"], started)


if __name__ == "__main__":
    unittest.main()

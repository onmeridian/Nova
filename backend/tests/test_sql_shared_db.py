"""SQL agent databases shared across copies: ingest under a lock, queries see the newest file."""

import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import duckdb
import pandas as pd

from nova.prebuilt_agents.sql_agent import utils
from nova.settings import settings
from nova.storage import redis as nova_redis
from nova.storage import shared_files
from tests.redis_testing import test_redis_url


def tables(path):
    conn = duckdb.connect(str(path), read_only=True)
    try:
        return sorted(name for (name,) in conn.execute("SHOW TABLES").fetchall())
    finally:
        conn.close()


class SharedDbTests(unittest.TestCase):
    def setUp(self):
        self.shared = tempfile.mkdtemp()
        self.root_a, self.root_b = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.csv = os.path.join(tempfile.mkdtemp(), "data.csv")
        pd.DataFrame({"n": [1, 2, 3]}).to_csv(self.csv, index=False)
        for patcher in (mock.patch.object(settings, "NOVA_SHARED_FILES", "local"),
                        mock.patch.object(settings, "NOVA_SHARED_DIR", self.shared),
                        mock.patch.object(settings, "REDIS_URL", ""),
                        # the engine builds a model client but these tests never call it; CI has no key
                        mock.patch.object(settings, "AZURE_OPENAI_ENDPOINT", "https://example.invalid"),
                        mock.patch.object(settings, "AZURE_OPENAI_API_KEY", "test-key")):
            patcher.start()
            self.addCleanup(patcher.stop)
        shared_files.reset_store()
        self.addCleanup(shared_files.reset_store)
        utils._engine_cache.clear()
        self.addCleanup(utils._engine_cache.clear)

    def on(self, root, fn):
        token = utils.db_root_override.set(utils.Path(root).resolve())
        try:
            return fn()
        finally:
            utils.db_root_override.reset(token)

    def cred(self):
        return {"user_id": "alice", "db_name": "sales"}

    def test_query_refresh_waits_for_an_ingest_on_this_copy(self):
        # a query must not swap the local file while an ingest on the same copy is writing it
        self.assertTrue(self.on(self.root_a, lambda: utils.ingest_to_duckdb(self.csv, "sales", "t1", user_id="alice")))
        done = threading.Event()
        holding = threading.Event()
        release = threading.Event()
        released_at_fetch = []
        store = shared_files.get_store()
        real_fetch = store.fetch_if_changed

        def watched_fetch(*args, **kwargs):
            released_at_fetch.append(release.is_set())
            return real_fetch(*args, **kwargs)

        def ingest_in_progress():
            with utils.db_lock("alice", "sales"):
                holding.set()
                release.wait(5)

        def query():
            with mock.patch.object(store, "fetch_if_changed", watched_fetch):
                self.on(self.root_a, lambda: utils._get_engine(self.cred()))
            done.set()

        holder = threading.Thread(target=ingest_in_progress)
        holder.start()
        holding.wait(5)
        reader = threading.Thread(target=query)
        reader.start()
        time.sleep(0.3)
        release.set()
        holder.join(5)
        reader.join(10)
        self.assertTrue(done.is_set())
        self.assertEqual(released_at_fetch, [True], "the query refreshed the file while the ingest held the lock")

    def test_other_copy_sees_new_table_after_ingest(self):
        self.assertTrue(self.on(self.root_a, lambda: utils.ingest_to_duckdb(self.csv, "sales", "t1", user_id="alice")))
        engine = self.on(self.root_b, lambda: utils._get_engine(self.cred()))
        self.assertEqual(tables(engine.db_path), ["t1"])
        time.sleep(0.05)
        self.assertTrue(self.on(self.root_a, lambda: utils.ingest_to_duckdb(self.csv, "sales", "t2", user_id="alice")))
        engine2 = self.on(self.root_b, lambda: utils._get_engine(self.cred()))
        self.assertIsNot(engine2, engine)  # the engine for the old file is not reused
        self.assertEqual(tables(engine2.db_path), ["t1", "t2"])
        self.assertEqual(len([k for k in utils._engine_cache if k.startswith("alice:sales")]), 1)

    def test_disabled_keeps_local_file_only(self):
        with mock.patch.object(settings, "NOVA_SHARED_FILES", ""):
            shared_files.reset_store()
            self.assertTrue(self.on(self.root_a, lambda: utils.ingest_to_duckdb(self.csv, "sales", "t1", user_id="alice")))
            path = self.on(self.root_a, lambda: utils.resolve_user_db_path("alice", "sales"))
        self.assertEqual(tables(path), ["t1"])
        self.assertEqual(os.listdir(self.shared), [])


class ConcurrentIngestTests(SharedDbTests):
    def setUp(self):
        url = test_redis_url()
        if url is None:
            self.skipTest("no test Redis (set NOVA_CODE_TEST_REDIS_URL)")
        super().setUp()
        patcher = mock.patch.object(settings, "REDIS_URL", url)
        patcher.start()
        self.addCleanup(patcher.stop)
        nova_redis.reset_clients()
        self.addCleanup(nova_redis.reset_clients)

    def test_concurrent_ingests_keep_both_tables(self):
        real_read = pd.read_csv

        def slow_read(*args, **kwargs):  # both copies are mid-ingest at the same time
            time.sleep(0.4)
            return real_read(*args, **kwargs)

        results = []

        def ingest(root, table):
            results.append(self.on(root, lambda: utils.ingest_to_duckdb(self.csv, "sales", table, user_id="alice")))

        with mock.patch.object(utils.pd, "read_csv", slow_read):
            threads = [threading.Thread(target=ingest, args=(self.root_a, "t1")),
                       threading.Thread(target=ingest, args=(self.root_b, "t2"))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(results, [True, True])
        final = os.path.join(self.shared, "check.db")
        shared_files.get_store().fetch_if_changed(shared_files.key("sqldb", "alice", "sales.db"), final, None)
        self.assertEqual(tables(final), ["t1", "t2"])

    def test_other_copy_sees_new_table_after_ingest(self):
        pass  # covered without Redis above

    def test_disabled_keeps_local_file_only(self):
        pass



class RoutesOffTheEventLoopTests(unittest.IsolatedAsyncioTestCase):
    """Ingest and query can wait up to a minute on the lock and on Blob: never on the event loop."""

    async def test_query_runs_in_a_worker_thread(self):
        from nova.prebuilt_agents.sql_agent import router

        seen = []

        def fake_chat(query, cred):
            seen.append(threading.current_thread() is threading.main_thread())
            return {"bot_answer": "ok"}

        req = router.SqlQueryRequest(query="how many?", database="sales")
        with mock.patch.object(router, "process_sql_chat", fake_chat), \
                mock.patch.object(router, "verify_audited_prompt", mock.AsyncMock()):
            await router.sql_agent_query(req, user={"_id": "alice"})
        self.assertEqual(seen, [False])

    async def test_upload_ingests_in_a_worker_thread(self):
        import io

        from starlette.datastructures import UploadFile

        from nova.prebuilt_agents.sql_agent import router

        seen = []

        def fake_ingest(*args, **kwargs):
            seen.append(threading.current_thread() is threading.main_thread())
            return True

        cwd = os.getcwd()
        os.chdir(tempfile.mkdtemp())
        self.addCleanup(os.chdir, cwd)
        upload = UploadFile(io.BytesIO(b"n\n1\n"), filename="data.csv")
        with mock.patch.object(router, "ingest_to_duckdb", fake_ingest), \
                mock.patch.object(router, "register_duckdb_mapping", mock.AsyncMock()):
            await router.sql_agent_upload(file=upload, db_name="sales", table_name=None, user={"_id": "alice"})
        self.assertEqual(seen, [False])


if __name__ == "__main__":
    unittest.main()

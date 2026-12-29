"""The real Execution Broker and audit store with the coding agent's policy. Only the database, catalog and
provider are faked."""

import asyncio
import copy
from unittest import mock

import pytest

from nova.code.connectors import Connector, ConnectorTool, Toolset
from nova.code.tool_policy import CodeToolPolicy
from nova.tools.catalog.capability_catalog import CapabilityCatalog
from nova.tools.governance.tool_execution_store import ToolExecutionStore
from nova.tools.mcp.client import McpToolClient
from nova.tools.schemas import ToolRef, ToolResult, ToolResultStatus
from tests.test_code_connectors import context
from tests.test_code_tool_policy import Catalog, spec, store


class Executions:
    def __init__(self):
        self.docs = {}

    def _get(self, doc, key):
        for part in key.split("."):
            doc = (doc or {}).get(part)
        return doc

    def _match(self, doc, query):
        return all(self._get(doc, k) > v["$gt"] if isinstance(v, dict) else self._get(doc, k) == v
                   for k, v in query.items())

    async def insert_one(self, doc):
        self.docs[doc["_id"]] = copy.deepcopy(doc)

    async def find_one(self, query, projection=None):
        return next((copy.deepcopy(d) for d in self.docs.values() if self._match(d, query)), None)

    async def find_one_and_update(self, query, update, **_):
        for doc in self.docs.values():
            if self._match(doc, query):
                for key, value in update.get("$set", {}).items():
                    *path, last = key.split(".")
                    target = doc
                    for part in path:
                        target = target.setdefault(part, {})
                    target[last] = value
                for key in update.get("$unset", {}):
                    doc.pop(key, None)
                return copy.deepcopy(doc)
        return None


def go(operation, answer="approved", provider=None):
    catalog = Catalog(allowed=(operation,))
    catalog_get_tool = catalog.get_active_tool

    async def get_tool(ref, owner_user_id=None):
        record = await catalog_get_tool(ref, owner_user_id="alice")
        return {**record, "spec": spec(operation).model_dump(mode="json")}

    catalog.get_active_tool = get_tool
    executions, calls = Executions(), []

    async def call_external(server, op, arguments, *, trace_id, execution_id, timeout_seconds, context):
        calls.append(op)
        if provider:
            await provider()
        return ToolResult(status=ToolResultStatus.SUCCESS, data={"done": op}, trace_id=trace_id,
                          tool_execution_id=execution_id)

    async def server_record(*a, **k):
        return {"spec": {"server_kind": "external", "transport": "streamable_http",
                         "endpoint_ref": "https://example.test/mcp", "authentication": {"mode": "none"}}}

    async def ask(details):
        return answer

    box = Toolset([Connector("linear", "1.0.0", "Linear", "", [ConnectorTool(
        operation, ToolRef(tool_id="linear.t", version="1.0.0"), spec(operation), "d")], "")],
        context(), CodeToolPolicy(store(), catalog))
    with mock.patch.object(ToolExecutionStore, "collection", staticmethod(lambda: executions)), \
            mock.patch.object(CapabilityCatalog, "get_active_tool", get_tool), \
            mock.patch.object(CapabilityCatalog, "get", server_record), \
            mock.patch.object(McpToolClient, "call_external", call_external):
        try:
            out = asyncio.run(box.run(next(iter(box.names)), {}, "act", ask))[0]
        except asyncio.CancelledError:
            out = None
    return out, calls, [d["status"] for d in executions.docs.values()]


def test_a_read_runs_and_is_recorded():
    assert go("list_issues") == ({"ok": True, "data": {"done": "list_issues"}}, ["list_issues"], ["success"])


def test_an_approved_write_resumes_and_is_recorded():
    assert go("create_issue") == ({"ok": True, "data": {"done": "create_issue"}}, ["create_issue"], ["success"])


@pytest.mark.parametrize("answer", ["rejected", "expired"])
def test_an_unapproved_write_never_reaches_the_provider(answer):
    out, calls, statuses = go("create_issue", answer)
    assert out["ok"] is False and calls == [] and statuses == [answer]


def test_stop_during_an_approved_call_closes_the_record():
    async def stopped():
        raise asyncio.CancelledError

    assert go("create_issue", provider=stopped) == (None, ["create_issue"], ["cancelled"])

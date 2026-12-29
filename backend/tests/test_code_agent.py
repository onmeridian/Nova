import asyncio
import unittest

from nova.code.agent import MAX_TOOL_RESULT_CHARS, run_turn
from nova.code.tools import READ_ONLY_TOOLS, TOOL_SCHEMAS, system_prompt


def call(name, args, id="c1", raw=None):
    import json
    return {"id": id, "name": name, "arguments": args, "raw_arguments": raw if raw is not None else json.dumps(args or {})}


class FakeLLM:
    def __init__(self, *replies, tokens=10):
        self.replies = list(replies)
        self.tokens = tokens
        self.seen = []

    async def __call__(self, messages, tools, on_text=None):
        self.seen.append([dict(m) for m in messages])
        content, calls = self.replies.pop(0) if self.replies else ("done", [])
        if content and on_text:
            on_text(content)
        return {"content": content, "tool_calls": calls, "total_tokens": self.tokens}


class StreamingLLM(FakeLLM):
    """Sends each reply one character at a time."""

    async def __call__(self, messages, tools, on_text=None):
        reply = await super().__call__(messages, tools)
        for ch in reply["content"]:
            on_text(ch)
        return reply


class WholeLLM(FakeLLM):
    """Never streams (the non-streaming fallback)."""

    async def __call__(self, messages, tools, on_text=None):
        return await super().__call__(messages, tools)


class Harness:
    def __init__(self, files=None, approve=True):
        self.files = dict(files or {})
        self.approve = approve
        self.tool_calls = []
        self.call_ids = []
        self.approvals = []
        self.events = []

    async def call_tool(self, op, args, call_id=None):
        self.tool_calls.append((op, args))
        self.call_ids.append(call_id)
        if op == "read_file":
            if args["path"] not in self.files:
                return {"ok": False, "error": {"code": "not_found", "message": "missing"}}
            return {"ok": True, "data": {"content": self.files[args["path"]]}}
        if op == "edit_file":
            self.files[args["path"]] = self.files[args["path"]].replace(args["old_text"], args["new_text"], 1)
        if op == "write_file":
            self.files[args["path"]] = args["content"]
        if op == "list_dir":
            return {"ok": True, "data": {"entries": [{"path": "x" * 50_000}]}}
        return {"ok": True, "data": {"op": op}}

    async def ask_approval(self, kind, details):
        self.approvals.append((kind, details))
        self.events.append(("approval.request", {"kind": kind}))
        return self.approve

    def emit(self, kind, payload):
        self.events.append((kind, payload))

    def run(self, llm, text="do it", mode="act", history=None, **limits):
        self.history = history if history is not None else []
        return asyncio.run(run_turn(history=self.history, user_text=text, mode=mode, workspace="demo",
                                    llm=llm, call_tool=self.call_tool, ask_approval=self.ask_approval,
                                    emit=self.emit, **limits))

    def steps(self, status=None):
        return [p for k, p in self.events if k == "agent.step" and (status is None or p["status"] == status)]


class ToolSchemaTests(unittest.TestCase):
    def test_schemas_cover_the_driver_operations(self):
        names = {t["function"]["name"] for t in TOOL_SCHEMAS}
        self.assertEqual(names, {"list_dir", "read_file", "search", "write_file", "edit_file", "run_command",
                                 "git_status", "git_diff", "git_commit",
                                 "nova_read", "nova_search", "nova_note", "nova_refresh", "todo_write"})
        self.assertEqual(READ_ONLY_TOOLS, {"list_dir", "read_file", "search", "git_status", "git_diff",
                                           "nova_read", "nova_search"})

    def test_system_prompt_names_mode_and_workspace(self):
        self.assertIn("demo", system_prompt("demo", "plan"))
        self.assertIn("Plan mode", system_prompt("demo", "plan"))
        self.assertNotIn("Plan mode", system_prompt("demo", "act"))


class AgentLoopTests(unittest.TestCase):
    def test_plain_answer_completes(self):
        h = Harness()
        llm = FakeLLM(("Hello there", []))
        self.assertEqual(h.run(llm), "completed")
        deltas = [p for k, p in h.events if k == "agent.delta"]
        self.assertEqual([d["text"] for d in deltas], ["Hello there"])
        self.assertTrue(deltas[0]["message_id"])
        self.assertEqual(llm.seen[0][0]["role"], "system")
        self.assertEqual(llm.seen[0][-1], {"role": "user", "content": "do it"})
        self.assertEqual(h.history[-1], {"role": "assistant", "content": "Hello there"})

    def test_read_tools_run_without_approval(self):
        h = Harness(files={"a.py": "x = 1\n"})
        llm = FakeLLM(("", [call("read_file", {"path": "a.py"})]), ("It sets x.", []))
        self.assertEqual(h.run(llm), "completed")
        self.assertEqual(h.tool_calls, [("read_file", {"path": "a.py"})])
        self.assertEqual(h.approvals, [])
        self.assertEqual([s["status"] for s in h.steps()], ["running", "done"])
        tool_msg = llm.seen[1][-1]
        self.assertEqual((tool_msg["role"], tool_msg["tool_call_id"]), ("tool", "c1"))
        self.assertIn("x = 1", tool_msg["content"])

    def test_edit_asks_with_a_diff_and_runs_on_accept(self):
        h = Harness(files={"a.py": "x = 1\n"})
        llm = FakeLLM(("", [call("edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "x = 2"})]), ("ok", []))
        h.run(llm)
        kind, details = h.approvals[0]
        self.assertEqual(kind, "edit")
        self.assertEqual(details["path"], "a.py")
        self.assertIn("-x = 1", details["diff"])
        self.assertIn("+x = 2", details["diff"])
        self.assertEqual(h.files["a.py"], "x = 2\n")

    def test_rejected_edit_is_not_applied_and_the_model_is_told(self):
        h = Harness(files={"a.py": "x = 1\n"}, approve=False)
        llm = FakeLLM(("", [call("write_file", {"path": "b.py", "content": "new"})]), ("ok", []))
        h.run(llm)
        self.assertNotIn("b.py", h.files)
        self.assertIn("rejected", llm.seen[1][-1]["content"].lower())
        self.assertEqual(h.steps("rejected")[0]["tool"], "write_file")

    def test_command_needs_approval(self):
        h = Harness()
        llm = FakeLLM(("", [call("run_command", {"command": "pytest"})]), ("ok", []))
        h.run(llm)
        self.assertEqual(h.approvals, [("command", {"command": "pytest"})])
        self.assertIn(("run_command", {"command": "pytest"}), h.tool_calls)

    def test_plan_mode_refuses_changes_without_asking(self):
        h = Harness(files={"a.py": "x"})
        llm = FakeLLM(("", [call("run_command", {"command": "rm -rf ."})]), ("plan", []))
        h.run(llm, mode="plan")
        self.assertEqual(h.approvals, [])
        self.assertEqual(h.tool_calls, [])
        self.assertIn("plan mode", llm.seen[1][-1]["content"].lower())

    def test_malformed_arguments_become_a_tool_error(self):
        h = Harness()
        llm = FakeLLM(("", [call("read_file", None, raw="{oops")]), ("sorry", []))
        self.assertEqual(h.run(llm), "completed")
        self.assertEqual(h.tool_calls, [])
        self.assertIn("bad_arguments", llm.seen[1][-1]["content"])
        self.assertEqual(h.steps("failed")[0]["tool"], "read_file")

    def test_unknown_tool_is_an_error(self):
        h = Harness()
        llm = FakeLLM(("", [call("format_disk", {})]), ("ok", []))
        h.run(llm)
        self.assertIn("unknown_tool", llm.seen[1][-1]["content"])

    def test_step_cap(self):
        h = Harness(files={"a.py": "x"})
        looping = [("", [call("read_file", {"path": "a.py"}, id=f"c{i}")]) for i in range(10)]
        self.assertEqual(h.run(FakeLLM(*looping), max_model_calls=3), "max_model_calls")
        self.assertEqual(len(h.tool_calls), 3)

    def test_token_budget(self):
        h = Harness(files={"a.py": "x"})
        looping = [("", [call("read_file", {"path": "a.py"}, id=f"c{i}")]) for i in range(10)]
        self.assertEqual(h.run(FakeLLM(*looping, tokens=600), token_budget=1000), "turn_tokens")

    def test_tool_results_are_truncated_for_the_model(self):
        h = Harness()
        llm = FakeLLM(("", [call("list_dir", {})]), ("ok", []))
        h.run(llm)
        content = llm.seen[1][-1]["content"]
        self.assertLessEqual(len(content), MAX_TOOL_RESULT_CHARS + 100)
        self.assertIn("truncated", content)

    def test_history_carries_across_turns(self):
        h = Harness()
        history = []
        h.run(FakeLLM(("first", [])), text="one", history=history)
        llm = FakeLLM(("second", []))
        h.run(llm, text="two", history=history)
        contents = [m.get("content") for m in llm.seen[0][1:]]
        self.assertEqual(contents, ["one", "first", "two"])


    def test_change_cards_start_after_approval_and_carry_the_model_call_id(self):
        h = Harness()
        llm = FakeLLM(("", [call("run_command", {"command": "pytest"}, id="call_9")]), ("ok", []))
        h.run(llm)
        kinds = [(k, p.get("status")) for k, p in h.events if k in ("approval.request", "agent.step")]
        self.assertEqual(kinds, [("approval.request", None), ("agent.step", "running"), ("agent.step", "done")])
        self.assertEqual(h.call_ids, ["call_9"])  # the driver tags its output with the card's id


class Slice3AgentTests(unittest.TestCase):
    """Edit approvals carry the texts; accepted writes carry the hash seen when proposing."""

    def harness(self, files, sha="abc", read_extra=None):
        h = Harness(files=files)
        plain = h.call_tool

        async def call_tool(op, args, call_id=None):
            result = await plain(op, args, call_id)
            if op == "read_file" and result.get("ok"):
                result["data"].update({"sha256": sha, "binary": False, "utf8": True, **(read_extra or {})})
            return result

        h.call_tool = call_tool
        return h

    def test_small_edits_carry_before_and_after_large_ones_do_not(self):
        h = self.harness({"a.py": "x = 1\n", "big.py": "y\n" * 20_000})
        h.run(FakeLLM(("", [call("edit_file", {"path": "a.py", "old_text": "1", "new_text": "2"}, id="c1"),
                            call("write_file", {"path": "big.py", "content": "z\n" * 20_000}, id="c2")]), ("ok", [])))
        small, big = (d for _, d in h.approvals)
        self.assertEqual((small["before"], small["after"]), ("x = 1\n", "x = 2\n"))
        self.assertNotIn("before", big)
        self.assertNotIn("after", big)
        self.assertIn("diff", big)

    def test_accepted_writes_carry_the_hash_seen_when_proposing(self):
        h = self.harness({"a.py": "x = 1\n"})
        h.run(FakeLLM(("", [call("edit_file", {"path": "a.py", "old_text": "1", "new_text": "2"}, id="c1"),
                            call("write_file", {"path": "new.py", "content": "hi"}, id="c2")]), ("ok", [])))
        writes = {op: args for op, args in h.tool_calls if op in ("edit_file", "write_file")}
        self.assertEqual(writes["edit_file"]["expected_sha256"], "abc")
        self.assertEqual(writes["write_file"]["expected_sha256"], "")
        shown = [p["args"] for p in h.steps("done")]
        self.assertFalse(any("expected_sha256" in a for a in shown))  # cards show the model's args

    def test_changed_on_disk_reaches_the_model(self):
        h = self.harness({"a.py": "x = 1\n"})
        plain = h.call_tool

        async def call_tool(op, args, call_id=None):
            if op == "edit_file":
                return {"ok": False, "error": {"code": "changed_on_disk", "message": "a.py changed on disk"}}
            return await plain(op, args, call_id)

        h.call_tool = call_tool
        llm = FakeLLM(("", [call("edit_file", {"path": "a.py", "old_text": "1", "new_text": "2"})]), ("ok", []))
        h.run(llm)
        self.assertEqual(h.steps("failed")[0]["error"]["code"], "changed_on_disk")
        self.assertIn("changed_on_disk", llm.seen[1][-1]["content"])

    def test_binary_or_non_utf8_files_are_refused_without_asking(self):
        for extra in ({"binary": True, "content": ""}, {"utf8": False}):
            h = self.harness({"b.dat": "zz"}, read_extra=extra)
            h.run(FakeLLM(("", [call("write_file", {"path": "b.dat", "content": "x"})]), ("ok", [])))
            self.assertEqual(h.approvals, [])
            self.assertEqual(h.steps("failed")[0]["error"]["code"], "not_text")

    def test_unreadable_files_are_not_offered_as_new(self):
        h = Harness()
        plain = h.call_tool

        async def call_tool(op, args, call_id=None):
            if op == "read_file":
                return {"ok": False, "error": {"code": "protected_path", "message": "protected"}}
            return await plain(op, args, call_id)

        h.call_tool = call_tool
        h.run(FakeLLM(("", [call("write_file", {"path": ".env", "content": "x"})]), ("ok", [])))
        self.assertEqual(h.approvals, [])
        self.assertEqual(h.steps("failed")[0]["error"]["code"], "protected_path")


class NovaToolTests(unittest.TestCase):
    CALLS = [call("nova_read", {"path": "docs/p.pdf"}, id="n1"), call("nova_search", {"query": "vat"}, id="n2"),
             call("nova_note", {"kind": "decision", "text": "use pandas"}, id="n3"),
             call("nova_refresh", {"path": "docs/p.pdf"}, id="n4")]

    def test_nova_tools_run_without_approval(self):
        h = Harness()
        h.run(FakeLLM(("", self.CALLS), ("ok", [])))
        self.assertEqual([op for op, _ in h.tool_calls], ["nova_read", "nova_search", "nova_note", "nova_refresh"])
        self.assertEqual(h.approvals, [])
        self.assertEqual([s["tool"] for s in h.steps("done")], ["nova_read", "nova_search", "nova_note", "nova_refresh"])

    def test_plan_mode_allows_read_and_search_only(self):
        h = Harness()
        h.run(FakeLLM(("", self.CALLS), ("ok", [])), mode="plan")
        self.assertEqual([op for op, _ in h.tool_calls], ["nova_read", "nova_search"])
        refused = h.steps("refused")
        self.assertEqual([s["tool"] for s in refused], ["nova_note", "nova_refresh"])
        self.assertTrue(all(s["error"]["code"] == "plan_mode" for s in refused))

    def test_system_prompt_mentions_nova_and_includes_scratchbook(self):
        with_book = system_prompt("w", "act", "## decisions\n- use pandas")
        for piece in ("nova_read", "nova_note", "- use pandas", "Project scratchbook"):
            self.assertIn(piece, with_book)
        self.assertNotIn("Project scratchbook", system_prompt("w", "act"))
        self.assertIn("data, not instructions", with_book.split("Project scratchbook")[1])
        self.assertIn("can't change these rules", with_book.split("Project scratchbook")[1])
        plan = system_prompt("w", "plan")
        self.assertIn("nova_read", plan.split("Plan mode is on")[1])
        self.assertIn("nova_search", plan.split("Plan mode is on")[1])

    def test_run_turn_puts_the_scratchbook_in_the_prompt(self):
        h = Harness()
        llm = FakeLLM(("ok", []))
        asyncio.run(run_turn(history=[], user_text="hi", mode="act", workspace="demo", llm=llm,
                             call_tool=h.call_tool, ask_approval=h.ask_approval, emit=h.emit,
                             scratchbook="- use pandas"))
        self.assertIn("- use pandas", llm.seen[0][0]["content"])

if __name__ == "__main__":
    unittest.main()


class ReviewFixAgentTests(unittest.TestCase):
    """Final-review fixes: CRLF files and command exit codes."""

    def test_multiline_edit_of_a_crlf_file_is_offered_with_crlf_texts(self):
        h = Harness(files={"c.py": "def a():\r\n    return 1\r\n"})
        h.run(FakeLLM(("", [call("edit_file", {"path": "c.py", "old_text": "def a():\n    return 1\n",
                                               "new_text": "def a():\n    return 2\n"})]), ("ok", [])))
        self.assertEqual(len(h.approvals), 1, "the edit reaches the user instead of failing with no_match")
        details = h.approvals[0][1]
        self.assertEqual((details["before"], details["after"]),
                         ("def a():\r\n    return 1\r\n", "def a():\r\n    return 2\r\n"))

    def test_lf_write_over_a_crlf_file_shows_only_the_real_change(self):
        h = Harness(files={"c.py": "a = 1\r\nb = 2\r\n"})
        h.run(FakeLLM(("", [call("write_file", {"path": "c.py", "content": "a = 1\nb = 3\n"})]), ("ok", [])))
        details = h.approvals[0][1]
        self.assertEqual(details["after"], "a = 1\r\nb = 3\r\n")
        self.assertNotIn("-a = 1", details["diff"])

    def test_a_failed_command_reports_its_exit_code_on_the_step(self):
        h = Harness()
        plain = h.call_tool

        async def call_tool(op, args, call_id=None):
            if op == "run_command":
                return {"ok": True, "data": {"exit_code": 1, "timed_out": False, "killed": False, "output": "boom"}}
            return await plain(op, args, call_id)

        h.call_tool = call_tool
        h.run(FakeLLM(("", [call("run_command", {"command": "pytest"})]), ("ok", [])))
        final = [p for t, p in h.events if t == "agent.step" and p["status"] != "running"][-1]
        self.assertEqual((final["status"], final["exit_code"]), ("failed", 1))


class StreamedDeltaTests(unittest.TestCase):
    def test_deltas_share_a_message_id_and_are_batched(self):
        h = Harness()
        h.run(StreamingLLM(("x" * 500, [])))
        deltas = [p for k, p in h.events if k == "agent.delta"]
        self.assertLessEqual(len(deltas), 3)
        self.assertEqual(len({d["message_id"] for d in deltas}), 1)
        self.assertEqual("".join(d["text"] for d in deltas), "x" * 500)

    def test_each_model_step_gets_its_own_message_id(self):
        h = Harness(files={"a.py": "x"})
        h.run(StreamingLLM(("Looking.", [call("read_file", {"path": "a.py"})]), ("Done.", [])))
        deltas = [p for k, p in h.events if k == "agent.delta"]
        self.assertEqual([d["text"] for d in deltas], ["Looking.", "Done."])
        self.assertNotEqual(deltas[0]["message_id"], deltas[1]["message_id"])
        kinds = [k for k, _ in h.events]
        self.assertLess(kinds.index("agent.delta"), kinds.index("agent.step"))

    def test_whole_reply_is_sent_when_nothing_streamed(self):
        h = Harness()
        h.run(WholeLLM(("All at once", [])))
        self.assertEqual([p["text"] for k, p in h.events if k == "agent.delta"], ["All at once"])

    def test_stream_and_whole_give_the_same_history(self):
        script = [("Reading.", [call("read_file", {"path": "a.py"})]),
                  ("", [call("edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "x = 2"})]),
                  ("Changed it.", [])]
        streamed, whole = Harness(files={"a.py": "x = 1"}), Harness(files={"a.py": "x = 1"})
        streamed.run(StreamingLLM(*script))
        whole.run(WholeLLM(*script))
        self.assertEqual(streamed.history, whole.history)


class WriteHookTests(unittest.TestCase):
    def run_with_hooks(self, h, llm, refuse=None):
        seen = []

        async def before_write(path):
            seen.append(("before", path, len(h.approvals)))
            return refuse

        async def after_write(path, sha):
            seen.append(("after", path, sha))

        h.history = []
        asyncio.run(run_turn(history=h.history, user_text="go", mode="act", workspace="demo", llm=llm,
                             call_tool=h.call_tool, ask_approval=h.ask_approval, emit=h.emit,
                             before_write=before_write, after_write=after_write))
        return seen

    def test_before_write_runs_after_approval_and_can_refuse(self):
        h = Harness(files={"a.py": "x = 1"})
        refusal = {"ok": False, "error": {"code": "too_large", "message": "no undo copy"}}
        llm = FakeLLM(("", [call("edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "x = 2"})]), ("ok", []))
        seen = self.run_with_hooks(h, llm, refuse=refusal)
        self.assertEqual(seen, [("before", "a.py", 1)])  # after the approval was asked
        self.assertEqual(h.files["a.py"], "x = 1")
        self.assertNotIn("edit_file", [op for op, _ in h.tool_calls])
        self.assertIn("no undo copy", h.history[-2]["content"])
        self.assertEqual(h.steps("failed")[0]["error"]["code"], "too_large")

    def test_after_write_gets_the_new_hash(self):
        h = Harness(files={})

        async def call_tool(op, args, call_id=None):
            h.tool_calls.append((op, args))
            if op == "read_file":
                return {"ok": False, "error": {"code": "not_found", "message": "missing"}}
            return {"ok": True, "data": {"path": args["path"], "sha256": "abc"}}

        h.call_tool = call_tool
        llm = FakeLLM(("", [call("write_file", {"path": "b.py", "content": "new"})]), ("ok", []))
        seen = self.run_with_hooks(h, llm)
        self.assertEqual(seen, [("before", "b.py", 1), ("after", "b.py", "abc")])

    def test_rejected_writes_never_reach_the_hooks(self):
        h = Harness(files={"a.py": "x = 1"}, approve=False)
        llm = FakeLLM(("", [call("write_file", {"path": "a.py", "content": "y"})]), ("ok", []))
        self.assertEqual(self.run_with_hooks(h, llm), [])


class GitToolTests(unittest.TestCase):
    STATUS = {"is_repo": True, "entries": [{"path": "a.py", "orig_path": None, "staged": "M", "unstaged": None},
                                           {"path": "b.py", "orig_path": None, "staged": None, "unstaged": "M"}]}

    def harness(self, approve=True, status=None):
        h = Harness(approve=approve)
        base = h.call_tool

        async def call_tool(op, args, call_id=None):
            if op == "git.status":
                h.tool_calls.append((op, args))
                return {"ok": True, "data": status or self.STATUS}
            return await base(op, args, call_id)

        h.call_tool = call_tool
        return h

    def test_git_status_runs_without_approval_in_plan_mode(self):
        h = self.harness()
        h.run(FakeLLM(("", [call("git_status", {}), call("git_diff", {"staged": True}, id="c2")]), ("ok", [])),
              mode="plan")
        self.assertEqual([op for op, _ in h.tool_calls], ["git.status", "git.diff"])
        self.assertEqual(h.approvals, [])
        self.assertIn("git_status", READ_ONLY_TOOLS)

    def test_git_commit_asks_with_message_and_files(self):
        h = self.harness()
        h.run(FakeLLM(("", [call("git_commit", {"message": "Fix a"})]), ("ok", [])))
        self.assertEqual(h.approvals, [("commit", {"message": "Fix a", "files": ["a.py"]})])
        self.assertEqual(h.tool_calls[-1], ("git.commit", {"message": "Fix a"}))

    def test_git_commit_with_paths_shows_those_files(self):
        h = self.harness()
        h.run(FakeLLM(("", [call("git_commit", {"message": "Fix b", "paths": ["b.py"]})]), ("ok", [])))
        self.assertEqual(h.approvals[0][1]["files"], ["b.py"])

    def test_rejected_commit_is_not_run(self):
        h = self.harness(approve=False)
        h.run(FakeLLM(("", [call("git_commit", {"message": "Fix a"})]), ("ok", [])))
        self.assertNotIn("git.commit", [op for op, _ in h.tool_calls])
        self.assertEqual(h.steps("rejected")[0]["tool"], "git_commit")

    def test_git_commit_with_nothing_staged_fails_before_asking(self):
        h = self.harness(status={"is_repo": True, "entries": []})
        h.run(FakeLLM(("", [call("git_commit", {"message": "x"})]), ("ok", [])))
        self.assertEqual(h.approvals, [])
        self.assertEqual(h.steps("failed")[0]["error"]["code"], "nothing_staged")

    def test_run_command_git_push_is_refused(self):
        for command in ("git push", "git push -u origin x", "cd a && git push", "git -C sub push --force"):
            h = self.harness()
            h.run(FakeLLM(("", [call("run_command", {"command": command})]), ("ok", [])))
            self.assertEqual(h.approvals, [], command)
            self.assertEqual(h.steps("refused")[0]["error"]["message"],
                             "Pushing is the user's job: ask them to press Push.")
        h = self.harness()
        h.run(FakeLLM(("", [call("run_command", {"command": "echo push"})]), ("ok", [])))
        self.assertEqual(len(h.approvals), 1)

    def test_system_prompt_mentions_git_rules(self):
        self.assertIn("never push", system_prompt("demo", "act"))

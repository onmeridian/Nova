from nova.code.skill_store import MemorySkillStore
from tests.test_code_runtime import DriverHarness, tool_call


def md(description, body):
    return f"---\ndescription: {description}\n---\n{body}\n"


class SkillTurnTests(DriverHarness):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        folder = self.root / ".claude" / "skills" / "release"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(md("How we release", "Tag, then deploy."), encoding="utf-8")
        self.mine = MemorySkillStore()
        await self.mine.save("alice", "sk_1", {"name": "review", "description": "Our review", "enabled": True,
                                              "instructions": "Read the diff first."})
        await self.mine.save("alice", "sk_2", {"name": "off", "description": "Switched off", "enabled": False,
                                              "instructions": "x"})
        self.rt.skill_store = lambda: self.mine
        self.seen = []
        original = self.llm.__call__

        async def recording(messages, tools, on_text=None):
            self.seen.append((messages, [t["function"]["name"] for t in tools]))
            return await original(messages, tools, on_text=on_text)

        self.rt.llm = recording

    async def test_the_agent_sees_names_and_loads_one_without_approval(self):
        await self.turn("ship it", ("", [tool_call("use_skill", {"name": "release"}, id="s1")]))
        system, tools = self.seen[0][0][0]["content"], self.seen[0][1]
        self.assertIn("release: How we release", system)
        self.assertIn("review: Our review", system)
        self.assertNotIn("Switched off", system)
        self.assertNotIn("Tag, then deploy.", system)
        self.assertIn("use_skill", tools)
        self.assertIn("Tag, then deploy.", self.seen[1][0][-1]["content"])
        self.assertEqual(self.of("approval.request"), [])

    async def test_slash_name_hands_the_skill_over_as_a_use_skill_result(self):
        # In the person's own message, Azure's filter reads "follow these instructions" as a jailbreak.
        await self.turn("/review the last commit")
        messages = self.seen[0][0]
        user, call, result = messages[-3:]
        self.assertEqual(user["content"], "/review the last commit")
        self.assertEqual(call["tool_calls"][0]["function"]["name"], "use_skill")
        self.assertEqual(result["tool_call_id"], call["tool_calls"][0]["id"])
        self.assertIn("Read the diff first.", result["content"])
        self.assertEqual([e.payload["tool"] for e in self.of("agent.step")], ["use_skill"])
        self.assertEqual(self.of("approval.request"), [])

    async def test_an_unknown_name_lists_what_exists(self):
        await self.turn("go", ("", [tool_call("use_skill", {"name": "nope"}, id="s1")]))
        for name in ("release", "review", "code-review"):
            self.assertIn(name, self.seen[1][0][-1]["content"])

    async def test_library_skills_are_offered_and_run_by_name(self):
        await self.turn("/code-review please")
        messages = self.seen[0][0]
        self.assertIn("frontend-design:", messages[0]["content"])
        self.assertIn("Read the whole diff", messages[-1]["content"])

    async def test_a_broken_account_store_keeps_project_skills(self):
        class Broken:
            async def list(self, owner):
                raise RuntimeError("down")
        self.rt.skill_store = lambda: Broken()
        await self.turn("go")
        self.assertIn("release: How we release", self.seen[0][0][0]["content"])
        self.assertIn("skills_unavailable", [e.payload.get("code") for e in self.of("error")])

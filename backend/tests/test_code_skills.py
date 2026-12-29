import asyncio
import tempfile
from pathlib import Path

from nova.code import skills
from nova.code.driver.workspace import Workspace, WorkspaceError


def md(name="review-code", description="Review code our way", body="Read the diff first."):
    head = f"name: {name}\n" if name else ""
    return f"---\n{head}description: {description}\n---\n{body}\n"


def test_parse_reads_the_header():
    s = skills.parse(md(description='"Quoted: yes"'), "folder")
    assert (s.name, s.description, s.body, s.problem) == ("review-code", "Quoted: yes", "Read the diff first.", "")


def test_parse_block_description_and_folder_name():
    s = skills.parse("---\r\ndescription: >\r\n  Two\r\n  lines\r\n---\r\nBody", "my-skill")
    assert (s.name, s.description, s.body) == ("my-skill", "Two lines", "Body")


def test_problems_are_named():
    assert skills.parse("no header", "a").problem
    assert skills.parse(md(description=""), "a").problem
    assert skills.parse(md(name="Bad Name!"), "a").problem
    assert skills.parse(md(body="x" * 21_000), "a").problem


def read(root):
    ws = Workspace(Path(root))

    async def call(op, args):
        try:
            return {"ok": True, "data": ws.execute(op, args)}
        except WorkspaceError as err:
            return {"ok": False, "error": {"code": err.code, "message": err.message}}

    return asyncio.run(skills.project_skills(call))


def test_project_skills_from_both_folders():
    with tempfile.TemporaryDirectory() as root:
        for folder, name in ((".claude", "one"), (".cursor", "two"), (".cursor", "one")):
            path = Path(root, folder, "skills", name)
            path.mkdir(parents=True, exist_ok=True)
            (path / "SKILL.md").write_text(md(name=None, description=f"{folder} {name}"), encoding="utf-8")
        found = read(root)
    assert [(s.name, s.description, s.source) for s in found] == [
        ("one", ".claude one", "project"), ("two", ".cursor two", "project")]


def test_no_skill_folders_is_fine():
    with tempfile.TemporaryDirectory() as root:
        assert read(root) == []


def test_merge_invoked_and_prompt():
    mine = skills.Skill("one", "account", "A", "account")
    theirs = skills.Skill("one", "project", "P", "project")
    broken = skills.Skill("two", "", "", "project", "No description.")
    merged = skills.merge([theirs, broken], [mine, skills.Skill("plan", "d", "B", "account")])
    assert [(s.name, s.source) for s in merged] == [("one", "project"), ("plan", "account")]
    assert skills.invoked("/one please", merged).body == "P"
    assert skills.invoked("/nothing", merged) is None and skills.invoked("say /one", merged) is None
    text = skills.prompt_for(merged)
    assert "one: project" in text and "approv" in text and skills.prompt_for([]) == ""

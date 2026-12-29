import unittest

from nova.code import skills

COMMANDS = {"clear", "model", "plan", "act", "review", "compact", "init", "help"}


class LibraryTests(unittest.TestCase):
    def test_55_usable_skills_that_leave_the_built_in_commands_alone(self):
        found = skills.library()
        names = [s.name for s in found]
        self.assertEqual(len(found), 55)
        self.assertEqual(len(set(names)), 55)
        self.assertEqual([(s.name, s.problem) for s in found if s.problem], [])
        self.assertFalse(COMMANDS & set(names))
        self.assertTrue(all(s.source == "library" and s.group and len(s.description) <= 120 for s in found))

    def test_own_and_project_skills_come_first_and_do_not_count_against_the_library(self):
        mine = [skills.Skill(f"mine-{i}", "d", "b", "account") for i in range(60)]
        override = skills.Skill("code-review", "ours", "b", "project")
        offered = skills.merge([override], mine, skills.library())
        self.assertEqual(len([s for s in offered if s.source != "library"]), skills.MAX_SKILLS)
        self.assertEqual(len(offered), skills.MAX_SKILLS + 54)
        self.assertEqual(next(s for s in offered if s.name == "code-review").description, "ours")

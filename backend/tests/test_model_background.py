"""Teams replies never run on a person's own key."""

import os
import unittest
from unittest import mock

from nova.integrations.teams import service as teams
from nova.llm import policy
from nova.llm.context import current_model
from nova.llm.policy import ModelUnavailable

AZURE = {"LLM_PROVIDER": "azure_openai", "AZURE_OPENAI_ENDPOINT": "https://company.openai.azure.com",
         "AZURE_OPENAI_API_KEY": "company-key", "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-4o"}

ACTIVITY = {"text": "hello", "channel_data": {"tenant": {"id": "t1"}}, "from_": {"aad_object_id": "a1"},
            "conversation": {"id": "c1"}, "channel_id": "msteams"}


class Collection:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, *a, **k):
        return self.doc

    async def update_one(self, *a, **k):
        return None


class Db(dict):
    def __getitem__(self, name):
        if name == teams.TEAMS_DEPLOYMENTS_COLLECTION:
            return Collection({"active_agent_id": "a", "user_id": "owner"})
        if name == "agents":
            return Collection({"agent_id": "a"})
        return Collection(None)


class TeamsModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for patcher in (mock.patch.dict(os.environ, AZURE, clear=True),
                        mock.patch.object(teams, "get_db", lambda: Db())):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def reply(self):
        seen = []

        async def run(*a, **k):
            seen.append(current_model())
            return {"response": "hi", "thread_id": "th"}

        with mock.patch.object(teams, "run_agent_with_quota", run):
            return await teams.process_teams_message(ACTIVITY), seen

    async def test_teams_never_uses_the_owners_own_key(self):
        with mock.patch.object(policy, "default_model_for", mock.AsyncMock(return_value="own:AB:m1")):
            answer, seen = await self.reply()
        self.assertEqual(answer, "hi")
        self.assertEqual((seen[0].source, seen[0].api_key), ("nova", "company-key"))
        self.assertIsNone(current_model())

    async def test_blocked_company_models_are_explained_in_teams(self):
        with mock.patch.object(teams, "model_for_request",
                               mock.AsyncMock(side_effect=ModelUnavailable("Every model is blocked."))):
            answer, seen = await self.reply()
        self.assertEqual((answer, seen), ("Every model is blocked.", []))


if __name__ == "__main__":
    unittest.main()

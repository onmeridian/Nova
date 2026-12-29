"""Company models: what the server's own configuration offers, with stable ids."""

import os
import unittest
from unittest import mock

from nova.llm import catalog
from nova.settings import settings

AZURE = {"LLM_PROVIDER": "azure_openai", "AZURE_OPENAI_ENDPOINT": "https://x.openai.azure.com",
         "AZURE_OPENAI_API_KEY": "k", "AZURE_OPENAI_DEPLOYMENT_NAME": "gpt-4o"}


class CatalogTests(unittest.TestCase):
    def models(self, env=None, nova="", code=""):
        with mock.patch.dict(os.environ, env or AZURE, clear=True), \
                mock.patch.object(settings, "NOVA_MODELS", nova), \
                mock.patch.object(settings, "NOVA_CODE_MODELS", code):
            return catalog.company_models()

    def test_default_model_is_the_llm_provider_one(self):
        first = self.models()[0]
        self.assertEqual((first.id, first.source, first.provider, first.name),
                         ("nova:azure_openai:gpt-4o", "nova", "azure_openai", "gpt-4o"))
        self.assertTrue(first.supports_tools)

    def test_nova_models_with_provider_prefix_and_without(self):
        env = dict(AZURE, ANTHROPIC_API_KEY="a")
        ids = [m.id for m in self.models(env, nova="Mini=gpt-4o-mini, anthropic:Claude=claude-sonnet-4")]
        self.assertEqual(ids, ["nova:azure_openai:gpt-4o", "nova:azure_openai:gpt-4o-mini",
                               "nova:anthropic:claude-sonnet-4"])
        self.assertEqual(self.models(env, nova="anthropic:Claude=claude-sonnet-4")[-1].label, "Claude")

    def test_provider_without_credentials_is_not_listed(self):
        ids = [m.id for m in self.models(nova="anthropic:x=y")]
        self.assertEqual(ids, ["nova:azure_openai:gpt-4o"])

    def test_code_models_keep_working(self):
        models = self.models(code="Fast=gpt-4o-mini,gpt-4o")
        self.assertEqual([m.id for m in models], ["nova:azure_openai:gpt-4o", "nova:azure_openai:gpt-4o-mini"])
        self.assertEqual(models[1].label, "Fast")

    def test_ollama_models_have_no_tools(self):
        models = self.models({"LLM_PROVIDER": "ollama", "OLLAMA_MODEL": "llama3.1:8b"})
        self.assertEqual(models[0].id, "nova:ollama:llama3.1:8b")
        self.assertFalse(models[0].supports_tools)

    def test_bad_model_id_raises(self):
        for bad in ("x", "nova:azure_openai:", "own::m", "other:a:b", ""):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                catalog.parse_model_id(bad)
        self.assertEqual(catalog.parse_model_id("nova:ollama:llama3.1:8b"), ("nova", "ollama", "llama3.1:8b"))


if __name__ == "__main__":
    unittest.main()

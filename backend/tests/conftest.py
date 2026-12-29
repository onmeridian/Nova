"""Tests use a fake company model, whatever model the local .env points at."""

import os

import nova.settings  # noqa: F401 - loads .env first, so the values below replace it

# Never called: tests that reach a model use fakes, and .invalid does not resolve.
os.environ["LLM_PROVIDER"] = "azure_openai"
os.environ["AZURE_OPENAI_ENDPOINT"] = "https://example.invalid"
os.environ["AZURE_OPENAI_API_KEY"] = "test-key"
os.environ["AZURE_OPENAI_DEPLOYMENT_NAME"] = "gpt-4o"

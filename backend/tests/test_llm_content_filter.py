import unittest

import httpx

from nova.llm import tool_calling as tc
from nova.llm.policy import ResolvedModel


def filtered(request):
    return httpx.Response(400, json={"error": {"code": "content_filter", "message": "secret-key-echo"}})


class ContentFilterMessageTests(unittest.IsolatedAsyncioTestCase):
    async def message(self, source, stream):
        model = ResolvedModel(id="m", label="m", name="gpt-x", provider="azure_openai", source=source,
                              endpoint="https://x.openai.azure.com", api_key="k", api_version="2024-10-21")
        with self.assertRaises(RuntimeError) as error:
            if stream:
                await tc.chat_streaming_with_fallback([{"role": "user", "content": "hi"}], [], model=model,
                                                      transport=httpx.MockTransport(filtered))
            else:
                await tc.chat_with_tools([{"role": "user", "content": "hi"}], [], model=model,
                                         transport=httpx.MockTransport(filtered))
        return str(error.exception)

    async def test_says_the_filter_blocked_it_and_nothing_of_the_body(self):
        for source in ("nova", "own"):
            for stream in (False, True):
                text = await self.message(source, stream)
                self.assertIn("content filter", text)
                self.assertNotIn("secret-key-echo", text)
                self.assertNotIn("connection", text)

"""Nova Code session protocol: envelope parsing, error codes and the published schema."""

import json
import unittest
from pathlib import Path

from nova.code.protocol import (
    MAX_FRAME_BYTES,
    PROTOCOL_VERSION,
    SUPPORTED_VERSIONS,
    Envelope,
    MessageType,
    ProtocolError,
    envelope_json_schema,
    parse_frame,
)

ROOT = Path(__file__).resolve().parents[1]
TYPES = {
    "hello", "welcome", "user.message", "agent.delta", "agent.step", "agent.todo", "session.compacted", "tool.request",
    "tool.output", "tool.result", "approval.request", "approval.decision", "run.cancel",
    "run.done", "fs.event", "session.state", "ping", "pong", "error", "tool.cancel", "driver.attach",
    "turn.stored", "code.rewind.plan", "code.rewind.plan.result", "code.rewind", "code.rewound",
    "code.commit.suggest", "code.commit.suggestion", "usage",
}


class ProtocolTests(unittest.TestCase):
    def code_of(self, raw):
        with self.assertRaises(ProtocolError) as caught:
            parse_frame(raw)
        return caught.exception.code

    def test_round_trip(self):
        original = Envelope(v=1, type=MessageType.PING, session_id="cs_1")
        parsed = parse_frame(original.model_dump_json())
        self.assertEqual(parsed.type, MessageType.PING)
        self.assertEqual(parsed.session_id, "cs_1")
        self.assertEqual(parsed.id, original.id)
        self.assertIsNone(parsed.seq)
        self.assertEqual(parsed.payload, {})

    def test_bytes_frames_are_accepted(self):
        env = parse_frame(b'{"v":1,"type":"hello","session_id":"cs_1","payload":{"last_seq":3}}')
        self.assertEqual(env.payload, {"last_seq": 3})

    def test_message_types_exact(self):
        self.assertEqual({m.value for m in MessageType}, TYPES)
        self.assertEqual(MessageType.USER_MESSAGE.value, "user.message")

    def test_versions(self):
        self.assertEqual(PROTOCOL_VERSION, 1)
        self.assertEqual(SUPPORTED_VERSIONS, frozenset({1}))

    def test_errors(self):
        self.assertEqual(self.code_of("x" * (MAX_FRAME_BYTES + 1)), "frame_too_large")
        self.assertEqual(self.code_of("{"), "bad_json")
        self.assertEqual(self.code_of('{"v":1,"type":"nope","session_id":"a"}'), "bad_envelope")
        self.assertEqual(self.code_of('{"v":2,"type":"ping","session_id":"a"}'), "unsupported_version")
        self.assertEqual(self.code_of('{"v":1,"type":"ping","session_id":"a","x":1}'), "bad_envelope")
        self.assertEqual(self.code_of('[1]'), "bad_envelope")
        self.assertEqual(self.code_of('{"v":1,"type":"ping","session_id":""}'), "bad_envelope")
        self.assertEqual(self.code_of('{"v":1,"type":"ping","session_id":"a","seq":-1}'), "bad_envelope")

    def test_frame_limit_counts_bytes_not_characters(self):
        # 600k two-byte characters is 1.2 MB on the wire.
        self.assertEqual(self.code_of('"' + "é" * 600_000 + '"'), "frame_too_large")

    def test_error_carries_message(self):
        with self.assertRaises(ProtocolError) as caught:
            parse_frame("{")
        self.assertTrue(caught.exception.message)

    def test_slice4_types_exist(self):
        from nova.code.protocol import MessageType
        values = {t.value for t in MessageType}
        for name in ("code.rewind.plan", "code.rewind.plan.result", "code.rewind", "code.rewound", "turn.stored"):
            self.assertIn(name, values)

    def test_schema_file_is_current(self):
        published = json.loads((ROOT / "docs/nova-code/protocol.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(published, envelope_json_schema())


if __name__ == "__main__":
    unittest.main()

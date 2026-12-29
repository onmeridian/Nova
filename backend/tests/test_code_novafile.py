import unittest

from nova.code.novafile.format import (
    Digest, DigestChunk, FormatError, add_note, header_text, new_workspace, parse, render,
)
from nova.code.novafile.ignore import is_ignored, parse_patterns
from nova.code.novafile.secrets import redact


def sample() -> Digest:
    return Digest(
        header={"kind": "digest", "source": "docs/tax.pdf", "sha256": "ab" * 32, "chunks": 2},
        summary="Tax is applied per invoice.\nRounded half-up.",
        outline=["4 Calculating tax .... p9–14 [c1–c2]", "4.2 Rounding .... p11 [c1]"],
        facts=["- rounding: half-up [c1 p11]"],
        tables=['t1 "Rates" 5 rows × 3 cols'],
        chunks=[DigestChunk("c1", 3, "4.2 Rounding", 412, "Amounts are rounded\nhalf-up to 2 decimals."),
                DigestChunk("c2", None, None, 5, "Tail.")],
        extra=[("glossary", "VAT: value added tax")],
    )


class FormatTests(unittest.TestCase):
    def test_render_parse_round_trip(self):
        d = sample()
        text = render(d)
        self.assertTrue(text.startswith("%NOVA 1\n{"))
        self.assertEqual(parse(text), d)

    def test_chunk_line_format(self):
        text = render(sample())
        self.assertIn("[c1 p3 §4.2 Rounding 412t]", text)
        self.assertIn("\n[c2 5t]\n", text)

    def test_header_text_has_no_chunks(self):
        text = header_text(sample())
        self.assertNotIn("## chunks", text)
        self.assertIn("## summary", text)
        self.assertNotIn("Amounts are rounded", text)

    def test_parse_refuses_other_versions(self):
        for bad in ("%NOVA 2\n{}", "hello", ""):
            with self.subTest(bad=bad), self.assertRaises(FormatError):
                parse(bad)

    def test_add_note_goes_under_its_section(self):
        text = add_note(new_workspace(), "pitfall", "tests need\nDocker")
        self.assertIn("- tests need Docker", text)
        self.assertLess(text.index("## pitfalls"), text.index("- tests need Docker"))
        self.assertLess(text.index("- tests need Docker"), text.index("## todo"))
        with self.assertRaises(ValueError):
            add_note(new_workspace(), "rumour", "x")


class RedactTests(unittest.TestCase):
    def test_redact_masks_common_secrets(self):
        secrets = [
            "AKIAABCDEFGHIJKLMNOP",
            "ghp_" + "a" * 36,
            "xoxb-123-456-abcdef",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abc123def456",
            "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----",
        ]
        for secret in secrets:
            with self.subTest(secret=secret[:12]):
                out = redact(f"before {secret} after")
                self.assertNotIn(secret, out)
                self.assertIn("[redacted]", out)
                self.assertTrue(out.startswith("before ") and out.endswith(" after"))
        for text, gone in (("conn AccountKey=abc123==; next", "abc123=="),
                           ('password = "hunter2hunter2"', "hunter2hunter2"),
                           ("api_key: sk-abcdefghijklmnop1234", "sk-abcdefghijklmnop1234")):
            with self.subTest(text=text):
                out = redact(text)
                self.assertNotIn(gone, out)
                self.assertIn("[redacted]", out)
        plain = "the password policy says 12 characters"
        self.assertEqual(redact(plain), plain)


class IgnoreTests(unittest.TestCase):
    def test_novaignore_patterns(self):
        patterns = parse_patterns("# c\n\nsecret/\n*.pdf\ndocs/private/**\n/root.docx")
        for path in ("secret/a.docx", "x/secret/b.pdf", "a/b.pdf", "docs/private/x/y.docx", "root.docx"):
            with self.subTest(path=path):
                self.assertTrue(is_ignored(path, patterns))
        for path in ("sub/root.docx", "docs/a.docx"):
            with self.subTest(path=path):
                self.assertFalse(is_ignored(path, patterns))


if __name__ == "__main__":
    unittest.main()

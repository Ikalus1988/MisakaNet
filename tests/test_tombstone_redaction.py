import json
import re
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from tombstone_to_draft import _generate_draft, _parse_tombstone, redact_snippet


class TestTombstoneRedaction(unittest.TestCase):
    def test_redacts_sensitive_snippets(self):
        cases = [
            (
                "github token",
                "ghp_abcdefghijklmnopqrstuvwxyzABCDEFGHIJ",
                "[REDACTED_GITHUB_TOKEN]",
            ),
            (
                "bearer token",
                "Bearer abcdefghijklmnopqrstuvwxyz1234567890",
                "Bearer [REDACTED]",
            ),
            (
                "email address",
                "developer@example.internal",
                "[REDACTED_EMAIL]",
            ),
            (
                "windows path",
                r"C:\Users\alice\project\secret.txt",
                "[REDACTED_PATH]",
            ),
            (
                "linux path",
                "/home/alice/project/secret.txt",
                "[REDACTED_PATH]",
            ),
            (
                "192.168 internal ip",
                "192.168.10.25",
                "[REDACTED_IP]",
            ),
            (
                "10.x internal ip",
                "10.42.0.7",
                "[REDACTED_IP]",
            ),
        ]

        for name, sensitive_value, expected_marker in cases:
            with self.subTest(name=name):
                redacted = redact_snippet(f"crash detail: {sensitive_value}")
                self.assertNotIn(sensitive_value, redacted)
                self.assertIn(expected_marker, redacted)

    def _secret_cases(self):
        return [
            (
                "github fine-grained pat",
                "github_pat_" + "11ABCDEFG0123456789_abcdefghijKLMNOPQRSTUV",
            ),
            ("aws access key", "AKIA" + "IOSFODNN7EXAMPLE"),
            ("slack token", "xoxb-" + "123456789012-abcdefghijklmnop"),
            (
                "pem private key",
                "-----BEGIN RSA " + "PRIVATE KEY-----\n"
                "MIIEowIBAAKCAQEA" + "secretmaterial\n"
                "-----END RSA " + "PRIVATE KEY-----",
            ),
            ("url user:pass", "https://alice:s3cr3tPass@db.example.com/x"),
            ("password assignment", "password=hunter2secret"),
            ("prefixed api key", "sk_live_" + "abcdef1234567890"),
            ("loopback ip", "127.0.0.1"),
            ("link-local metadata ip", "169.254.169.254"),
            ("cgnat ip", "100.64.1.2"),
        ]

    def test_redacts_extended_secret_families(self):
        for name, sensitive_value in self._secret_cases():
            with self.subTest(name=name):
                redacted = redact_snippet(f"crash detail: {sensitive_value}")
                self.assertNotIn(sensitive_value, redacted)
                if "PRIVATE KEY" in sensitive_value:
                    self.assertNotIn("PRIVATE KEY", redacted)
                    self.assertNotIn("secretmaterial", redacted)
                    self.assertIn("[REDACTED_PRIVATE_KEY]", redacted)
                if sensitive_value == "https://alice:s3cr3tPass@db.example.com/x":
                    self.assertNotIn("s3cr3tPass", redacted)
                    self.assertIn("[REDACTED_URL_CREDENTIAL]", redacted)
                if sensitive_value == "password=hunter2secret":
                    self.assertNotIn("hunter2secret", redacted)
                    self.assertIn("[REDACTED_CREDENTIAL]", redacted)
                if sensitive_value in {"127.0.0.1", "169.254.169.254", "100.64.1.2"}:
                    self.assertIn("[REDACTED_IP]", redacted)

    def test_generated_draft_never_leaks_secrets(self):
        snippet = "\n".join(value for _name, value in self._secret_cases())
        payload = {
            "pid": 1234,
            "timestamp": "2026-10-21T12:00:00.000Z",
            "reason": "process_crash",
            "exit_code": 1,
            "snippet": snippet,
            "host": "box-127.0.0.1",
        }
        tombstone = _parse_tombstone(payload)
        _filename, body = _generate_draft(tombstone, "tombstone.json", "")

        for name, sensitive_value in self._secret_cases():
            with self.subTest(name=name, via="_parse_tombstone"):
                self.assertNotIn(sensitive_value, body)
        self.assertNotIn("s3cr3tPass", body)
        self.assertNotIn("hunter2secret", body)
        self.assertNotIn("secretmaterial", body)
        self.assertNotIn("127.0.0.1", body)
        self.assertNotIn("169.254.169.254", body)

        # Even if a caller hands `_generate_draft` an unredacted tombstone.
        raw_tombstone = {
            "pid": 1234,
            "timestamp": "2026-10-21T12:00:00.000Z",
            "reason": "crash github_pat_"
            + "11ABCDEFG0123456789_abcdefghijKLMNOPQRSTUV",
            "exit_code": 1,
            "snippet": snippet,
            "host": "alice:s3cr3tPass@db.example.com",
            "node_id": "unknown",
        }
        _filename2, raw_body = _generate_draft(raw_tombstone, "tombstone.json", "")
        for name, sensitive_value in self._secret_cases():
            with self.subTest(name=name, via="raw tombstone"):
                self.assertNotIn(sensitive_value, raw_body)
        self.assertNotIn("s3cr3tPass", raw_body)

    def test_snippet_fence_stays_balanced_when_snippet_contains_backticks(self):
        for run_len in (3, 4):
            with self.subTest(run_len=run_len):
                backticks = "`" * run_len
                snippet = f"boom\n{backticks}\n--> <script>alert('x')</script>\n{backticks}\nend"
                payload = {
                    "pid": 1,
                    "timestamp": "2026-10-21T12:00:00.000Z",
                    "reason": "process_crash",
                    "exit_code": 1,
                    "snippet": snippet,
                    "host": "build-1",
                }
                _filename, body = _generate_draft(_parse_tombstone(payload), "t.json", "")
                expected_fence = "`" * (run_len + 1)

                marker = "### 崩溃现场（错误正文）\n\n"
                self.assertIn(marker, body)
                after = body.split(marker, 1)[1]
                lines = after.splitlines()
                self.assertEqual(lines[0], f"{expected_fence}text")
                close_at = lines.index(expected_fence, 1)
                fenced = "\n".join(lines[1:close_at])
                self.assertIn(backticks, fenced)
                self.assertIn("--> <script>alert('x')</script>", fenced)
                self.assertIn(
                    "## Root Cause",
                    "\n".join(lines[close_at + 1 : close_at + 4]),
                )

    def test_html_comment_cannot_be_closed_early(self):
        payload = {
            "pid": 7,
            "timestamp": "2026-10-21T12:00:00.000Z",
            "reason": "crash --> injected <script>alert(1)</script>",
            "exit_code": 1,
            "snippet": "trace --> <script>alert(2)</script> <!-- fake",
            "host": "build-1",
        }
        _filename, body = _generate_draft(_parse_tombstone(payload), "t.json", "")

        match = re.search(r"<!-- 原始墓碑数据: (.*?) -->", body, re.DOTALL)
        self.assertIsNotNone(match)
        comment_payload = match.group(1)
        self.assertNotIn("--> <script>", comment_payload)
        self.assertIn("\\u002d\\u002d>", comment_payload)
        parsed = json.loads(comment_payload)
        self.assertEqual(parsed["pid"], 7)
        self.assertIn("trace --> <script>", parsed["snippet"])
        # The escaped JSON comment does not create a second closing marker
        # before its real end.
        self.assertEqual(body.count("原始墓碑数据:"), 1)


if __name__ == "__main__":
    unittest.main()

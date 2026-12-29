"""No real account, agent or paid quota needed for the tunnel checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from deploy import tunnel


class DedicatedAgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        overrides = patch.multiple(
            tunnel, RUNTIME=self.root, ACCOUNT=self.root / "account.dpapi",
            CONFIG=self.root / "ngrok.yml", LOCK=self.root / "tunnel.lock",
            STOP=self.root / "tunnel-stop",
        )
        overrides.start()
        self.addCleanup(overrides.stop)
        self.origin = "http://127.0.0.1:18746"
        self.domain = "example.ngrok-free.dev"

    def save_domain(self, domain):
        tunnel.ACCOUNT.write_text(json.dumps({"domain": domain, "protectedToken": "dummy"}))

    def test_missing_or_invalid_credentials_cannot_reuse_another_agent(self):
        start = Mock()
        check = Mock()
        with self.assertRaises(RuntimeError):
            tunnel.publish(self.origin + "/", start, check)
        (self.root / "excluded-domain").write_text(self.domain)
        for host in ("example.com", self.domain, "../bad", "localhost"):
            self.save_domain(host)
            with self.assertRaises(RuntimeError):
                tunnel.publish(self.origin + "/", start, check)
        start.assert_not_called()
        check.assert_not_called()

    def test_agent_config_has_no_credential_or_public_control_port(self):
        cfg = tunnel.configuration("https://" + self.domain, self.origin)
        self.assertRegex(cfg["agent"]["web_addr"], r"^127\.0\.0\.1:\d+$")
        self.assertNotIn("token", json.dumps(cfg))
        self.assertFalse(cfg["endpoints"][0]["inspect"])

    def test_start_verifies_exact_endpoint_and_respects_ownership(self):
        self.save_domain(self.domain)
        base = "https://" + self.domain
        spawn, check = Mock(), Mock()
        spawn.return_value.poll.return_value = None
        with patch.object(tunnel, "active", side_effect=[False, True]), \
                patch.object(tunnel, "verify_endpoint", return_value=True) as verify:
            self.assertEqual(tunnel.publish(self.origin + "/", spawn, check), base + "/")
        verify.assert_called_once_with(json.loads(tunnel.CONFIG.read_text()), base, self.origin)
        check.assert_called_once_with(base + "/")
        self.assertEqual(spawn.call_count, 1)
        with patch.object(tunnel, "active", return_value=False):
            tunnel.unpublish()
        self.assertFalse(tunnel.STOP.exists())
        with patch.object(tunnel, "active", side_effect=[True, False]):
            tunnel.unpublish()
        self.assertTrue(tunnel.STOP.exists())

    def test_inspection_and_mismatched_url_fail_verification(self):
        base = "https://" + self.domain
        config = tunnel.configuration(base, self.origin)
        endpoint = config["endpoints"][0]
        with patch.object(tunnel.HTTP, "open") as get:
            for changes, expected in (({}, True), ({"inspect": True}, False),
                                      ({"url": "https://other.ngrok-free.dev"}, False),
                                      ({"upstream": {"url": "http://127.0.0.1:1"}}, False)):
                get.return_value.__enter__.return_value.read.return_value = json.dumps(
                    {"endpoints": [dict(endpoint, **changes)]})
                self.assertIs(tunnel.verify_endpoint(config, base, self.origin), expected)


if __name__ == "__main__":
    unittest.main()

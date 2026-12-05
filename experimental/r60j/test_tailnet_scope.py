import unittest
from unittest.mock import patch

import private_run


class TailnetScopeTests(unittest.TestCase):
    def status(self, relay_tags=("tag:r60j-relay",)):
        return {
            "BackendState": "Running",
            "Self": {"Tags": ["tag:r60j-runner"]},
            "Peer": {
                "relay": {"DNSName": "r60j-relay.example.ts.net.", "Tags": list(relay_tags),
                          "AllowedIPs": ["100.64.0.4/32"], "PrimaryRoutes": []},
                "peer-a": {"DNSName": "other-a.example.ts.net.", "Tags": ["tag:other"],
                            "AllowedIPs": ["100.64.0.5/32"], "PrimaryRoutes": []},
                "peer-b": {"DNSName": "other-b.example.ts.net.", "Tags": ["tag:other"],
                            "AllowedIPs": ["100.64.0.6/32"], "PrimaryRoutes": []},
            },
        }

    def verify_with(self, status):
        with patch.object(private_run, "tailnet_identity", return_value=status), \
             patch.object(private_run.subprocess, "check_output",
                          return_value=b'{"RouteAll":false,"ExitNodeID":"","ExitNodeIP":""}'), \
             patch.object(private_run.socket, "create_connection", side_effect=OSError("closed")):
            return private_run.verify_tailnet("https://r60j-relay.example.ts.net")

    def test_other_visible_peers_are_allowed(self):
        receipt = self.verify_with(self.status())
        self.assertEqual(receipt["visible_peers"], 3)
        self.assertTrue(receipt["relay_tag_verified"])

    def test_wrong_relay_tag_is_rejected(self):
        with self.assertRaises(private_run.TailnetScopeError):
            self.verify_with(self.status(("tag:r60j-runner",)))

    def test_runner_disconnects_then_reconnects_for_transfers(self):
        from unittest.mock import call
        with patch.dict("os.environ", {"R60J_TAILSCALE_SOCKET": "/tmp/test-socket"}), \
             patch.object(private_run.subprocess, "run") as run, \
             patch.object(private_run, "tailnet_identity") as identity:
            private_run.set_runner_tailnet_connected(False)
            private_run.set_runner_tailnet_connected(True)
        self.assertEqual(run.call_args_list[0].args[0][-1], "down")
        self.assertEqual(run.call_args_list[1].args[0][3], "up")
        identity.assert_called_once()


if __name__ == "__main__":
    unittest.main()

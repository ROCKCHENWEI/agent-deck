import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("interactive_relay", Path(__file__).resolve().parents[1] / "interactive_relay.py")
relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(relay)


class RelayTest(unittest.TestCase):
    def test_fixed_target_and_rejection(self):
        with tempfile.TemporaryDirectory() as root:
            control = Path(root) / "control"
            control.mkdir()
            calls = []
            def run(request):
                (control / "request.json").write_text(json.dumps(request))
                relay.poll(root, "workspace-id", "surface-id", "window-id", lambda *args: calls.append(args) or "ok")
                return json.loads((control / "response.json").read_text())
            self.assertTrue(run({"id":"0123456789abcdef", "action":"send", "text":"hello", "surface":"other"})["ok"])
            self.assertIn("surface-id", calls[0])
            self.assertNotIn("other", calls[0])
            self.assertFalse(run({"id":"0123456789abcdef", "action":"send", "text":"bad\ncommand"})["ok"])
            self.assertFalse(run({"id":"0123456789abcdef", "action":"other"})["ok"])
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()

"""Offline checks with synthetic data. No account or real tracking data needed."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import wristwire as sp


def archive(fit=None, name="../../outside.fit"):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(name, fit if fit is not None else bytes.fromhex("0c100000000000002e464954") + CRC)
    return data.getvalue()


CRC = bytes.fromhex("9a42")


class Tests(unittest.TestCase):
    def test_stdio(self):
        messages = [{"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list"}]
        data = "".join(json.dumps(m) + "\n" for m in messages)
        out = subprocess.check_output([sys.executable, "-I", sp.__file__], input=data, text=True)
        init, listing = map(json.loads, out.splitlines())
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        tools = listing["result"]["tools"]
        self.assertEqual([x["name"] for x in tools], ["garmin_day", "garmin_activities", "garmin_download_fit"])
        self.assertFalse(tools[-1]["annotations"]["readOnlyHint"])

    def test_client_setup(self):
        for command in ("codex", "claude"):
            output = subprocess.check_output([sys.executable, "-I", sp.__file__, command], text=True)
            self.assertIn("wristwire.py", output)
            self.assertNotIn("connect-personal-api-key", output)
            if command == "claude":
                config = json.loads(output)["mcpServers"]["wristwire"]
                self.assertEqual(config["args"], ["-I", str(Path(sp.__file__).resolve())])

    def test_day(self):
        row = {"startLatitude": 44, "hrvSummary": {"lastNightAvg": 39}, "samples": [1, 2]}
        result = sp.summarize(row)["summaries"][0]
        self.assertEqual(result["metrics"], {"lastNightAvg": 39})
        self.assertEqual(result["arrays"], {"samples": 2})

    @patch.object(sp, "authorize", return_value="test")
    def test_strict_threshold(self, auth):
        rows = [dict(activityId=i, distance=d, activityType={"typeKey": "running"},
                     startTimeLocal="2025-03-10 08:00:00") for i,d in enumerate([16093.44,16094],1)]
        with patch.object(sp, "request", return_value=json.dumps(rows)):
            result = sp.activities("2025-03-01", "2025-03-31", "running", 10)
        self.assertEqual([r["activity_id"] for r in result], ["2"])

    def test_invalid_arguments(self):
        with patch.object(sp, "authorize") as auth:
            for args in [{"activity_id": "../1"}, {"activity_id": "23", "path": "elsewhere"},
                         {"activity_id": 1}, {"activity_id": "٢"}, {"activity_id": "0"}]:
                result = sp.handle("tools/call", dict(name="garmin_download_fit", arguments=args))
                self.assertTrue(result["isError"])
            with self.assertRaises(sp.Problem):
                sp.activities("2025-01-01", "2025-02-01")
            auth.assert_not_called()

    def test_invalid_archives(self):
        for blob in [b"not a zip", archive(b"bad"), archive(name="file.tcx"),
                     archive(bytes.fromhex("0c100000000000002e4649540000"))]:
            with self.assertRaises(sp.Problem):
                sp.unpack(blob)

    @patch.object(sp, "authorize", return_value="test")
    def test_safe_output(self, auth):
        with tempfile.TemporaryDirectory() as root, patch.object(sp, "request", return_value=archive()), \
                patch.object(sp, "OUTPUT", Path(root)/"private"/"fit"):
            result = sp.download("123")
            path = Path(result["path"])
            self.assertEqual(path, sp.OUTPUT/"activity-123.fit")
            self.assertFalse((Path(root)/"outside.fit").exists())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(sp.download("123")["status"], "already saved")
            path.write_bytes(b"keep")
            with self.assertRaises(sp.Problem):
                sp.download("123")
            self.assertEqual(path.read_bytes(), b"keep")
            path.unlink()
            path.symlink_to(Path(root)/"other")
            with self.assertRaises(sp.Problem):
                sp.download("123")

    def test_private_key(self):
        with tempfile.TemporaryDirectory() as root, patch.object(sp, "KEY", Path(root)/"key"):
            sp.KEY.write_text("synthetic")
            sp.KEY.chmod(0o644)
            with self.assertRaises(sp.Problem):
                sp.authorize()


if __name__ == "__main__":
    unittest.main()

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("inspect_session", Path(__file__).parents[1] / "inspect_session.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class AuditTests(unittest.TestCase):
    def test_clean_session(self):
        with tempfile.TemporaryDirectory() as path:
            directory = Path(path)
            (directory / "session.json").write_text(json.dumps({"state": "closed", "eeg_required": True}))
            (directory / "frames.jsonl").write_text(json.dumps({"file": "test.mp4", "frame": 0}) + "\n")
            (directory / "events.jsonl").write_text(json.dumps({"type": "video_finalized", "file": "test.mp4", "status": 2, "error": ""}) + "\n")
            (directory / "part-0001-eeg.jsonl").write_text(json.dumps({"type": "sample", "values": [0] * 8, "host_ns": 1000000000, "received_host_ns": 1001000000}) + "\n")
            (directory / "test.mp4").touch()
            self.assertTrue(audit.inspect(directory)["passed_structural_audit"])

    def test_incomplete_session_and_partial_json(self):
        with tempfile.TemporaryDirectory() as path:
            directory = Path(path)
            (directory / "session.json").write_text(json.dumps({"state": "open", "eeg_required": True}))
            (directory / "events.jsonl").write_text('{"broken":')
            report = audit.inspect(directory)
            self.assertFalse(report["passed_structural_audit"])
            self.assertEqual(len(report["issues"]), 4)

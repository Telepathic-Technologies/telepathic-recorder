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

    def test_truncated_metadata_and_split_utf8_preserve_recoverable_rows(self):
        with tempfile.TemporaryDirectory() as path:
            directory = Path(path)
            (directory / "session.json").write_bytes(b'{"state":')
            source = directory / "events.jsonl"
            raw = b'{"type":"error"}\n{"message":"\xc3'
            source.write_bytes(raw)
            report = audit.inspect(directory)
            self.assertFalse(report["passed_structural_audit"])
            self.assertEqual(report["counts"]["error"], 1)
            self.assertTrue(any("events.jsonl:2" in issue for issue in report["issues"]))
            self.assertTrue(any("session.json" in issue for issue in report["issues"]))
            self.assertEqual(source.read_bytes(), raw)

    def test_invalid_rows_do_not_hide_later_records(self):
        with tempfile.TemporaryDirectory() as path:
            directory = Path(path)
            (directory / "session.json").write_text('{"state":"closed","mode":"typing_only"}')
            malformed = [None, {"type": []}, {"type": "frame"}, {"type": "video_finalized", "file": 0},
                         {"type": "sample", "values": None, "host_ns": None, "received_host_ns": 3}]
            rows = malformed + [{"type": "sample", "values": [0]*8, "host_ns": 2, "received_host_ns": 4}]
            (directory / "events.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            report = audit.inspect(directory)
            self.assertFalse(report["passed_structural_audit"])
            self.assertEqual(report["counts"]["malformed_rows"], len(malformed))
            self.assertEqual(report["counts"]["sample"], 1)

    def test_missing_metadata_and_many_bad_rows_bound_the_diagnostics(self):
        with tempfile.TemporaryDirectory() as path:
            directory = Path(path)
            (directory / "events.jsonl").write_bytes(b'{\n'*5000)
            report = audit.inspect(directory)
            self.assertFalse(report["passed_structural_audit"])
            self.assertEqual(report["counts"]["malformed_rows"], 5000)
            self.assertLess(len(report["issues"]), 100)

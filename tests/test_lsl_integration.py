"""Synthetic EEG only; never reads screen or keyboard. Requires installed pylsl."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid


@unittest.skipUnless(sys.platform == "darwin" and importlib.util.find_spec("pylsl"), "macOS and pylsl required")
class IntegrationTests(unittest.TestCase):
    def test_synthetic_eeg_round_trip(self):
        import pylsl
        name = "Telepathic-SYNTHETIC-" + uuid.uuid4().hex
        outlet = pylsl.StreamOutlet(pylsl.StreamInfo(name, "EEG", 8, 250, "float32", name))
        stopped = threading.Event()

        def produce():
            while not stopped.is_set():
                outlet.push_sample([float(i) for i in range(8)])
                stopped.wait(0.004)

        thread = threading.Thread(target=produce, daemon=True)
        thread.start()
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready.json"
            command = [sys.executable, "-u", str(Path(__file__).parents[1] / "eeg_bridge.py"),
                       "--stream-name", name, "--ready-file", str(ready)]
            output_path = Path(directory) / "eeg.jsonl"
            output_file = output_path.open("w")
            process = subprocess.Popen(command, stdout=output_file, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 18
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), "bridge failed to receive synthetic EEG")
                time.sleep(0.1)
                process.terminate()
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr)
                output_file.close()
                rows = [json.loads(line) for line in output_path.read_text().splitlines()]
                samples = [row for row in rows if row["type"] == "sample"]
                self.assertGreater(len(samples), 1)
                self.assertEqual(samples[0]["values"], list(range(8)))
                self.assertLess(abs(samples[-1]["received_host_ns"] - samples[-1]["host_ns"]), 1_000_000_000)
                self.assertEqual(rows[0]["type"], "stream_metadata")
                self.assertEqual(rows[-1]["type"], "bridge_stopped")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)
                output_file.close()
                stopped.set()
                thread.join(timeout=2)


    def test_future_dated_stream_never_becomes_ready(self):
        import pylsl
        name = "Telepathic-FUTURE-SYNTHETIC-" + uuid.uuid4().hex
        outlet = pylsl.StreamOutlet(pylsl.StreamInfo(name, "EEG", 8, 250, "float32", name))
        stopped = threading.Event()
        def produce():
            while not stopped.is_set():
                outlet.push_sample([0.0]*8, timestamp=pylsl.local_clock()+1.9)
                stopped.wait(0.004)
        thread = threading.Thread(target=produce, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                ready = Path(directory)/"ready.json"
                command = [sys.executable,"-u",str(Path(__file__).parents[1]/"eeg_bridge.py"),
                           "--stream-name",name,"--ready-file",str(ready)]
                process = subprocess.run(command,capture_output=True,text=True,timeout=18)
                self.assertEqual(process.returncode,1)
                self.assertFalse(ready.exists())
                self.assertIn('future',process.stderr)
                rows=[json.loads(line) for line in process.stdout.splitlines()]
                self.assertTrue(any(r['type']=='clock_violation' for r in rows))
                self.assertFalse(any(r['type']=='sample' for r in rows))
        finally:
            stopped.set()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()

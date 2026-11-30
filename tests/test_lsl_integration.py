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
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 18
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), "bridge failed to receive synthetic EEG")
                time.sleep(0.1)
                process.terminate()
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr)
                rows = [json.loads(line) for line in stdout.splitlines()]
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
                stopped.set()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()

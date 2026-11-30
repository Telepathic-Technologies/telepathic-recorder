import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("eeg_bridge", Path(__file__).parents[1] / "eeg_bridge.py")
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)


class Stream:
    def __init__(self, name="headset", count=8, rate=250):
        self._name, self.count, self.rate = name, count, rate

    def type(self): return "EEG"
    def name(self): return self._name
    def channel_count(self): return self.count
    def nominal_srate(self): return self.rate


class BridgeTests(unittest.TestCase):
    def test_rejects_ambiguous_devices(self):
        with self.assertRaisesRegex(ValueError, "exactly one"):
            bridge.choose_stream([Stream(), Stream("other")], "", 8)

    def test_named_device_and_width(self):
        wanted = Stream()
        self.assertIs(bridge.choose_stream([wanted, Stream("other")], "headset", 8), wanted)
        with self.assertRaisesRegex(ValueError, "channels"):
            bridge.choose_stream([Stream(count=16)], "", 8)

    def test_invalid_rate(self):
        with self.assertRaisesRegex(ValueError, "sampling rate"):
            bridge.choose_stream([Stream(rate=0)], "", 8)

    def test_source_clock_mapping_preserves_arrival_time(self):
        row = bridge.map_sample(list(range(8)), 10.0, 0.25, 100, 99_000_000_000, 8)
        self.assertEqual(row["host_ns"], 10_250_000_100)
        self.assertEqual(row["received_host_ns"], 99_000_000_000)
        self.assertEqual(row["source_lsl_seconds"], 10.0)

    def test_rejects_bad_samples(self):
        for values, stamp in [([0] * 7, 10), ([float("nan")] * 8, 10), ([0] * 8, 0)]:
            with self.assertRaises(ValueError):
                bridge.map_sample(values, stamp, 0, 0, 100, 8)


if __name__ == "__main__":
    unittest.main()

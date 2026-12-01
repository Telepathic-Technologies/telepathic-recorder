import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parents[1]))
import typing_training as task
import eeg_bridge as bridge

class TimingTests(unittest.TestCase):
    def record(self, source, receipt):
        return {'host_ns': source, 'received_host_ns': receipt}

    def test_rejects_observed_future_offset(self):
        quality = bridge.ClockQuality()
        with self.assertRaisesRegex(ValueError, 'future'):
            quality.observe(self.record(2_900_000_000, 1_000_000_000))

    def test_rejects_stale_and_backwards_samples(self):
        quality = bridge.ClockQuality()
        with self.assertRaisesRegex(ValueError, 'old'):
            quality.observe(self.record(1_000_000_000, 1_500_000_000))
        quality.observe(self.record(1_000_000_000, 1_001_000_000))
        with self.assertRaisesRegex(ValueError, 'backwards'):
            quality.observe(self.record(999_000_000, 1_002_000_000))

    def test_valid_clock_and_tightest_bracket(self):
        quality = bridge.ClockQuality()
        record = self.record(1_000_000_000, 1_001_000_000)
        quality.observe(record)
        self.assertEqual(record['receipt_minus_sample_ns'], 1_000_000)
        with patch.object(bridge, 'host_ns', side_effect=[100,120,200,202]):
            offset, midpoint, _, bracket = bridge.clock_mapping(lambda: 0, samples=2)
        self.assertEqual((offset,midpoint,bracket), (201,201,2))

class SessionTests(unittest.TestCase):
    def test_typing_only_files_and_permanent_close(self):
        with tempfile.TemporaryDirectory() as parent:
            session = task.Session(parent, 'synthetic', 1)
            session.log('down', key_name='a', trial=0)
            session.close()
            data = (session.path/'keyboard.jsonl').read_text()
            session.log('down', key_name='b')
            self.assertEqual((session.path/'keyboard.jsonl').read_text(), data)
            metadata=json.loads((session.path/'session.json').read_text())
            self.assertEqual(metadata['mode'], 'typing_only')
            self.assertFalse(metadata['screen_recorded'])
            self.assertEqual(metadata['state'], 'closed')

if __name__=='__main__': unittest.main()

class InputScopeTests(unittest.TestCase):
    def make_task(self):
        from unittest.mock import Mock
        t=task.Task.__new__(task.Task)
        t.root=Mock(); t.entry=Mock(); t.session=Mock()
        t.root.focus_get.return_value=t.entry
        t.active=True; t.await_next=False; t.trial_open=True
        t.trial=0; t.part=1; t.prompts=['hello']; t.begin_trial=Mock()
        t.entry.get.return_value='hello'
        return t

    def test_no_keys_when_unfocused(self):
        from types import SimpleNamespace
        t=self.make_task();t.root.focus_get.return_value=None
        t.key_down(SimpleNamespace())
        t.session.log.assert_not_called()

    def test_return_release_keeps_original_trial(self):
        from types import SimpleNamespace
        t=self.make_task()
        event=SimpleNamespace(keycode=36,keysym='Return',char='\r',time=10,state=0)
        t.key_down(event)
        self.assertEqual(t.trial,0)
        t.key_up(event)
        calls=t.session.log.call_args_list
        self.assertEqual(calls[-1].args[0],'up')
        self.assertEqual(calls[-1].kwargs['trial'],0)
        self.assertEqual(t.trial,1)

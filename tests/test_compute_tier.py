"""CLI regressions for git diff --name-status input (requires PyYAML)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / '.telepathic/compute_tier.py'


class TierTests(unittest.TestCase):
    def run_tier(self, record):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            policy = root / '.telepathic/change-policy.yml'
            policy.parent.mkdir()
            policy.write_text('rules: [{tier: 1, tier_on_add: 3, paths: [eeg_bridge.py]}]\n')
            (root / 'paths').write_text(record + '\n')
            return subprocess.run([sys.executable, str(CLI), '--paths-from', 'paths'],
                                  cwd=root, text=True, capture_output=True)

    def test_rename_and_copy_score_both_paths(self):
        for status in ('R087', 'C100'):
            for paths in ('notes.txt\teeg_bridge.py', 'eeg_bridge.py\tnotes.txt'):
                with self.subTest(status=status, paths=paths):
                    result = self.run_tier(f'{status}\t{paths}')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('computed=1 effective=1', result.stdout)

    def test_renamed_policy_is_not_a_bootstrap_addition(self):
        result = self.run_tier('R100\told.yml\t.telepathic/change-policy.yml\nM\teeg_bridge.py')
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('POLICY VIOLATION', result.stderr)

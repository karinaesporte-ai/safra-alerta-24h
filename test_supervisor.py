import json
from pathlib import Path
import sys
import tempfile
import unittest
from supervisor import atomic_json, delay, run_cycle


class Tests(unittest.TestCase):
    def call(self, output, code=0, state=None):
        return run_cycle([sys.executable, '-c', f'print({output!r}); raise SystemExit({code})'],
                         state or {'last_success': None}, 3)

    def test_commit(self):
        s = self.call('{"ok":true,"committed":true}')
        self.assertEqual(s['status'], 'worker_success')
        self.assertTrue(s['last_success'])

    def test_uncommitted(self):
        s = self.call('{"ok":true,"committed":false}', state={'last_success':'previous'})
        self.assertEqual(s['status'], 'worker_failure')
        self.assertEqual(s['last_success'], 'previous')

    def test_invalid_response(self):
        self.assertEqual(self.call('not json')['consecutive_failures'], 1)

    def test_retry_after(self):
        s = self.call('{"ok":false,"retry_after_seconds":7200}', 1)
        self.assertGreaterEqual(delay(120, 1, 1800, s['retry_after_seconds']), 7200)

    def test_backoff(self):
        self.assertEqual(delay(120, 0, 1800), 120)
        self.assertGreaterEqual(delay(120, 2, 1800), 480)

    def test_timeout(self):
        s = run_cycle([sys.executable,'-c','import time; time.sleep(5)'],{},0.1)
        self.assertEqual(s['error'],'TimeoutExpired')

    def test_atomic(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/'health.json'
            atomic_json(p, {'ok': True})
            self.assertEqual(json.loads(p.read_text()), {'ok':True})


if __name__ == '__main__':
    unittest.main()

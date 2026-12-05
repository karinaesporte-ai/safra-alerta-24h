#!/usr/bin/env python3
"""Reference scheduler: runs a separately implemented collector; never publishes alerts itself."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import random
import subprocess
import time


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def delay(interval, failures, cap, retry_after=0):
    if not failures:
        return interval
    return max(retry_after, min(cap, interval * 2 ** min(failures, 10))) + random.uniform(0, min(15, interval / 10))


def atomic_json(path, data):
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def run_cycle(command, state, timeout):
    state['last_attempt'] = utc()
    state['retry_after_seconds'] = 0
    try:
        # Worker stdout must be a small JSON object, no secrets. Nonzero = failure.
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=timeout, check=False, text=True)
        if len(proc.stdout) > 16384:
            raise ValueError('invalid_worker_response')
        result = json.loads(proc.stdout)
        retry = result.get('retry_after_seconds', 0)
        if isinstance(retry, int) and not isinstance(retry, bool) and retry >= 0:
            state['retry_after_seconds'] = retry
        if proc.returncode or result.get('ok') is not True or result.get('committed') is not True:
            raise ValueError('worker_failed_or_uncommitted')
        state.update(last_success=utc(), consecutive_failures=0, status='worker_success', error=None)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        state.update(consecutive_failures=state.get('consecutive_failures', 0)+1,
                     status='worker_failure', error=type(exc).__name__)
    return state


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--interval', type=int, default=120)
    p.add_argument('--timeout', type=int, default=90)
    p.add_argument('--state-dir', type=Path, required=True)
    p.add_argument('--once', action='store_true')
    p.add_argument('--authorized', action='store_true', help='operator confirmed source limits and authorization')
    p.add_argument('command', nargs=argparse.REMAINDER)
    args = p.parse_args()
    cmd = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not args.authorized or not cmd or args.interval < 120 or not 0 < args.timeout < args.interval:
        p.error('authorization, worker command, interval >=120s and positive timeout < interval required')
    # Linux/Unix deployment: exclusive advisory lock. Lock automatically released at process exit.
    import fcntl
    args.state_dir.mkdir(parents=True, exist_ok=True)
    with (args.state_dir / 'supervisor.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            p.error('another supervisor is running')
        path = args.state_dir / 'health.json'
        state = json.loads(path.read_text()) if path.exists() else {'last_success': None, 'consecutive_failures': 0}
        if not args.once and state.get('next_attempt'):
            # Honor previous backoff after a service restart.
            due = dt.datetime.fromisoformat(state['next_attempt'])
            time.sleep(max(0, (due-dt.datetime.now(dt.timezone.utc)).total_seconds()))
        while True:
            # A hung worker must be detectable by an external health check.
            state.update(status='running', last_attempt=utc())
            atomic_json(path, state)
            run_cycle(cmd, state, args.timeout)
            wait = delay(args.interval, state['consecutive_failures'], 1800, state['retry_after_seconds'])
            state['next_attempt'] = (dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=wait)).isoformat()
            atomic_json(path, state)
            print(json.dumps(state, ensure_ascii=False), flush=True)
            if args.once:
                return int(state['consecutive_failures'] > 0)
            time.sleep(wait)


if __name__ == '__main__':
    raise SystemExit(main())

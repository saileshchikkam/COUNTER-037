"""Run core tests and give each native window test a fresh Qt process."""
import os
from pathlib import Path
from subprocess import run
import sys
from unittest import defaultTestLoader


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT)]

from test_studio import StudioTests


def check():
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path[:2]))
    initial = run([sys.executable, '-m', 'unittest', '-v', 'test_domain', 'test_storage'], cwd=ROOT, env=environment)
    failures = ['Financial or storage suite'] if initial.returncode else []
    web_environment = dict(environment, QT_QPA_PLATFORM='offscreen')
    web = run([sys.executable, '-m', 'unittest', '-v', 'test_web'], cwd=ROOT, env=web_environment)
    if web.returncode:
        failures.append('Material Web bridge suite')
    widget_tests = defaultTestLoader.getTestCaseNames(StudioTests)
    for name in widget_tests:
        case = f'test_studio.StudioTests.{name}'
        result = run([sys.executable, '-m', 'unittest', '-v', case], cwd=ROOT, env=environment)
        if result.returncode:
            failures.append(f'{name} (exit {result.returncode})')
    if failures:
        print(f"Failed checks: {', '.join(failures)}", file=sys.stderr)
        return 1
    print(f'Financial, storage and web bridge suites succeeded. {len(widget_tests)} isolated Qt tests succeeded.')
    return 0


if __name__ == '__main__':
    raise SystemExit(check())

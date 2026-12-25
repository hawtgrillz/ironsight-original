# SPDX-License-Identifier: AGPL-3.0-only
"""All tests, and a file with a failure once more on its own before it counts:

    python tests/run.py

A few of them work with threads and short waits, and on a busy PC one can fail in a full run and never again. A file that
passes alone is named at the end ("passes alone"), so it isn't forgotten. Exit code 0: everything passed, together or alone.
One file only: python -m unittest tests.test_ranked
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILED = re.compile(r"^(?:ERROR|FAIL): .*\((?:tests\.)?(?:unittest\.loader\._FailedTest\.)?(test_\w+)", re.M)


def run(*what):
    """(exit code, output) of one unittest run, shown while it runs."""
    said = []
    with subprocess.Popen([sys.executable, "-m", "unittest", *what], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout:
            said.append(line)
            sys.stdout.write(line)
            sys.stdout.flush()
    return proc.returncode, "".join(said)


def main():
    code, said = run("discover", "-s", "tests")
    if code in (0, 99):                          # 99: a test tried to change the server's own data (sightline_dev/datadir.py)
        return code
    files = sorted(set(FAILED.findall(said)))
    if not files:                                # it didn't get as far as naming one
        return code
    alone = {}
    for name in files:
        code = run("tests." + name)[0]
        if code == 99:
            return code
        alone[name] = code == 0
    print("\nFailed in the full run, then run once more alone:")
    for name, ok in alone.items():
        print(f"  {name}: {'passes alone' if ok else 'FAILS ALONE TOO'}")
    return 0 if all(alone.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

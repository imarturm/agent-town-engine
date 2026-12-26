"""Run tests in parallel, one process per test: python3 -m tests.run [module ...]"""
import os, subprocess, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor
from town import sandbox


def ids(suite):
    for t in suite:
        yield from ids(t) if isinstance(t, unittest.TestSuite) else [t.id()]


def one(name):
    with tempfile.TemporaryDirectory(prefix="town-test-", ignore_cleanup_errors=True) as d:      # never the real data
        r = subprocess.run([sys.executable, "-m", "unittest", name], capture_output=True, text=True, env={**os.environ, "TOWN_DATA": d})
    return name, r.returncode, r.stderr


if __name__ == "__main__":
    mods = sys.argv[1:]
    load = unittest.defaultTestLoader
    suite = load.loadTestsFromNames(["tests." + m for m in mods]) if mods else load.discover("tests", top_level_dir=".")
    names = list(ids(suite))
    sandbox.build()
    with ThreadPoolExecutor(5) as ex:
        done = list(ex.map(one, names))
    bad = [d for d in done if d[1]]
    for n, _, err in bad:
        print(f"--- {n}\n{err[-2500:]}")
    skipped = [n for n, code, err in done if not code and "OK (skipped=" in err]
    print(f"{len(done) - len(bad) - len(skipped)} of {len(done)} tests passed" + f", {len(skipped)} left out: {', '.join(skipped)}" * bool(skipped))
    sys.exit(bool(bad))

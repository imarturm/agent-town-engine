"""Tests write in a throwaway folder. Without this, those that start a run by themselves would leave it among the owner's own runs in data/, and clean up there too."""
import atexit, os, shutil, sys, tempfile

if "unittest" in sys.argv[0] and "TOWN_DATA" not in os.environ:      # not the tools beside them: dev_site reads real runs
    os.environ["TOWN_DATA"] = tempfile.mkdtemp(prefix="town-test-"); atexit.register(shutil.rmtree, os.environ["TOWN_DATA"], True)

from town import jobs      # after TOWN_DATA is set

SLOW, SETS = ("paint_shop", "hill_route", "rota", "banquet"), {k: [*s] for k, s in jobs.SETS.items()}
if "unittest" in sys.argv[0]:      # these four search for seconds to make one job, which was most of the suite's time. test_jobs tests them, from SETS
    for s in jobs.SETS.values():
        s[:] = [t for t in s if t.__name__ not in SLOW]

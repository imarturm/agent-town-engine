"""The engine. The name it can be installed under, its command and its version stand here and nowhere else: deploy/open.py puts them into the packages."""
import os, pathlib, shlex, shutil, sys

NAME, COMMAND, VERSION = "model-experiments", "model-experiments", "0.1.0"
INSTALLED = pathlib.Path(__file__).with_name("files").is_dir()      # as a package it has its other files in here, and next to it in a copy of the repository

for k in [k for k in os.environ if k.startswith("AGENT_TOWN_")]:      # what the settings were called before the project got its name of today
    os.environ.setdefault("MODEL_EXPERIMENTS_" + k[11:], os.environ[k])


def mine(new):
    """A file or folder of this program in the home folder. Where only the one with the older name is there, that one, so nobody has to move their keys."""
    home = pathlib.Path(os.environ.get("HOME", "~")).expanduser(); old = home / new.replace("model-experiments", "agent-town")
    return old if old.exists() and not (home / new).exists() else home / new


def typed():
    """What to type to start the engine again, the way it was started now."""
    if said := os.environ.get("MODEL_EXPERIMENTS_COMMAND"):    # by npm/run.js, or for the runs of an experiment
        return said
    at = pathlib.Path(sys.argv[0] if sys.argv else "")
    if at.name not in (NAME, COMMAND):
        return "python -m world"
    if any(p.startswith(("archive-v", "environments-v")) for p in pathlib.Path(sys.prefix).parts):      # the store of uv, for programs that were not installed
        return f"uvx {NAME}"
    found = shutil.which(at.name); return at.name if found and os.path.samefile(found, at) else shlex.quote(str(at))


ME = typed()

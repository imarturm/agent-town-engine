"""The engine. The name it can be installed under, its command and its version stand here and nowhere else: deploy/open.py puts them into the packages."""
import os, pathlib, shlex, shutil, sys

NAME, COMMAND, VERSION = "model-experiments", "model-experiments", "0.1.0"
OPENS_AT = ""                                           # "https://modelexperiments.com" once that shows the site: then the commands use it, and deploy/open.py links to it
if OPENS_AT:
    os.environ.setdefault("MODEL_EXPERIMENTS_SITE", OPENS_AT)
INSTALLED = pathlib.Path(__file__).with_name("files").is_dir()      # as a package it has its other files in here, and next to it in a copy of the repository


def mine(name):
    """A file or folder of this program in the home folder."""
    return pathlib.Path(os.environ.get("HOME", "~")).expanduser() / name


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

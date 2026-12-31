"""Runs one command on the computer that the agents of a run share (model_experiments/computer.py), as root inside its sealed container.
Reads one JSON question, prints one JSON answer. The agents own this computer and may have changed anything on it, this answer too:
whoever reads it checks it. Shared files stand in /run. The rest of the disk is theirs and is not part of the records."""
import base64, hashlib, json, os, pathlib, subprocess, sys, time

SHARED, OWN = pathlib.Path("/shared"), pathlib.Path("/var/lib/shared")
LEFT_OUT = {"node_modules", "__pycache__", "target", "venv"}      # and every folder whose name begins with a dot


def mark(raw):
    return hashlib.sha256(raw).hexdigest()


def raw_of(name, text):
    """A file as it stands on the disk. One that is not text is kept in the records as a data: address."""
    head, sep, body = text[:120].partition(";base64,")
    return base64.b64decode(text[len(head) + len(sep):]) if sep and head.startswith("data:") else text.encode()


def text_of(name, raw):
    try:
        if b"\0" not in raw:
            return raw.decode()
    except UnicodeDecodeError:
        pass
    import mimetypes
    kind = {"glb": "model/gltf-binary", "wasm": "application/wasm", "woff2": "font/woff2"}.get(name.rpartition(".")[2].lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    return f"data:{kind};base64," + base64.b64encode(raw).decode()


def shared():
    for at, folders, files in os.walk(SHARED):
        folders[:] = [f for f in folders if f not in LEFT_OUT and not f.startswith(".")]
        for f in files:
            p = pathlib.Path(at, f)
            if not p.is_symlink() and p.is_file():
                yield str(p.relative_to(SHARED)), p


def main():
    q = json.load(sys.stdin); fresh = not OWN.exists()
    if fresh and q["going"]:                             # it was started anew, so it needs every file again
        return print(json.dumps(dict(fresh=True)))
    OWN.mkdir(parents=True, exist_ok=True); SHARED.mkdir(exist_ok=True); (OWN / "used").touch()
    had = json.loads((OWN / "files.json").read_text()) if (OWN / "files.json").exists() else {}      # as they last were in the records: {name: [mark, size, time]}
    for name, text in q["put"].items():
        p = SHARED / name; p.parent.mkdir(parents=True, exist_ok=True); raw = raw_of(name, text); p.write_bytes(raw)
        s = p.stat(); had[name] = [mark(raw), s.st_size, s.st_mtime_ns]
    for name in q["gone"]:
        (SHARED / name).unlink(missing_ok=True); had.pop(name, None)
    n = 1 + max((int(p.stem) for p in OWN.glob("*.log") if p.stem.isdigit()), default=0); log = OWN / f"{n}.log"
    with open(log, "wb") as out:
        p = subprocess.Popen(["/bin/bash", "-c", q["command"]], cwd=SHARED, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                             env={"HOME": "/root", "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "TERM": "dumb", "USER": "root"})
    began = time.monotonic()
    try:
        code = p.wait(q["wait"])
    except subprocess.TimeoutExpired:
        code = None
    with open(log, "rb") as f:
        size = f.seek(0, 2); f.seek(max(0, size - 4 * q["output"])); said = f.read().decode(errors="replace")[-q["output"]:]
    new, large, much, now = {}, [], 0, set()
    for name, p in shared():
        now.add(name); s = p.stat(); old = had.get(name)
        if old and old[1:] == [s.st_size, s.st_mtime_ns]:
            continue
        if s.st_size > q["each"] or much + s.st_size > q["all"] or len(new) >= 2000:
            large.append(name); continue
        raw = p.read_bytes(); m = mark(raw)
        if not old or old[0] != m:
            new[name] = text_of(name, raw); much += len(raw)
        had[name] = [m, s.st_size, s.st_mtime_ns]
    gone = [k for k in had if k not in now]
    for k in gone:
        had.pop(k)
    (OWN / "files.json").write_text(json.dumps(had))
    seen = None
    if q.get("look"):
        try:
            sys.path.append("/usr/lib/python3/dist-packages")
            from PIL import Image
            i = Image.open(SHARED / q["look"]).convert("RGB"); i.thumbnail((1280, 1000)); seen = [i.width, i.height, base64.b64encode(i.tobytes()).decode()]
        except Exception as e:
            seen = f"{type(e).__name__}: {e}"[:200]
    print(json.dumps(dict(job=n, code=code, said=said, size=size, seconds=round(time.monotonic() - began, 1), fresh_start=fresh, new=new, gone=gone, large=large[:20], seen=seen)))


main()

"""Runs inside Lean's container, which has no network, no disk to write to and no rights. One step for each call, so that nothing a proof
does can reach the step that judges it. Every line it prints is untrusted by the host, except in the step `check`, where no text of anybody's is run.

goal:   compiles the statement           {goal}                -> {ok, said, goal}
prove:  compiles the proof against it    {goal: file, proof}   -> {ok, said, solution}
check:  replays both files through Lean's kernel, then says what was proved and on which axioms   {goal: file, solution: file} -> {ok, said, right, goal, axioms}"""
import base64, json, os, pathlib, subprocess, sys

W = pathlib.Path("/tmp/w"); W.mkdir()
ENV = {"PATH": "/lean/bin", "LEAN_PATH": "/lean/lib/lean:/tmp/w", "HOME": "/tmp", "LEAN_NUM_THREADS": "1"}
req = json.loads(sys.stdin.buffer.read())
print(json.dumps({"locked": True}), flush=True)


def lean(*a):
    try:
        r = subprocess.run(["/lean/bin/" + a[0], *a[1:]], cwd=W, env=ENV, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=req["seconds"])
        return r.returncode == 0, r.stdout[:20_000].decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return False, "Lean did not finish in time"


def made(name, text):
    (W / f"{name}.lean").write_text(text)
    ok, said = lean("lean", "-o", f"{name}.olean", f"{name}.lean")
    f = W / f"{name}.olean"
    return ok and f.is_file(), said, base64.b64encode(f.read_bytes()).decode() if ok and f.is_file() else None


def given(name, data):
    (W / f"{name}.olean").write_bytes(base64.b64decode(data))


if req["step"] == "goal":
    ok, said, f = made("Goal", f"abbrev Goal : Prop :=\n{req['goal']}\n")
    out = dict(ok=ok, said=said, goal=f)
elif req["step"] == "prove":
    given("Goal", req["goal"])
    ok, said, f = made("Solution", req["proof"])
    out = dict(ok=ok, said=said, solution=f)
else:
    given("Goal", req["goal"]); given("Solution", req["solution"])
    ok, said = lean("leanchecker", "Goal", "Solution")
    out = dict(ok=False, said=said)
    if ok:
        ok, said = lean("lean", "--run", "/check.lean")
        out = dict(ok=ok, said="" if ok else said, **(json.loads(said) if ok else {}))
print(json.dumps(out), flush=True)

# Lean 4, for checking proofs. Only what that needs is kept. Pinned by hash, one for each kind of processor.
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS get
RUN python3 - <<'PY'
import hashlib, pathlib, platform, tarfile, urllib.request
name, want = {"aarch64": ("linux_aarch64", "58a922df91f3ffb084639f0cacc2cf370716c520a41d26c2a4da7e22fc31078f"), "x86_64": ("linux", "dd354d8f12414de3ca9c53290c70c38f4272bd6d6c9b659da24fd3438873bea1")}[platform.machine()]
f = pathlib.Path("/tmp/lean.tar.zst"); h = hashlib.sha256()
with urllib.request.urlopen(f"https://github.com/leanprover/lean4/releases/download/v4.37.1/lean-4.37.1-{name}.tar.zst") as r, f.open("wb") as w:
    while part := r.read(1 << 20):
        h.update(part); w.write(part)
assert h.hexdigest() == want, "not the file that was pinned"
with tarfile.open(f, "r:zst") as t:
    for m in t:
        p = m.name.split("/", 1)[-1]
        if p in ("bin/lean", "bin/leanchecker") or p.startswith("lib/lean/") and not p.startswith("lib/lean/Lake") and (".olean" in p or ".so" in p or ".ir" in p) or p.startswith("lib/") and ".so" in p and "clang" not in p.lower() and "llvm" not in p.lower():
            m.name = "lean/" + p; t.extract(m, "/", filter="data")
PY
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
COPY --from=get /lean /lean
COPY lean.py check.lean /
USER 65534:65534
ENTRYPOINT ["/usr/bin/timeout", "-s", "KILL", "150", "/usr/bin/env", "-i", "/usr/local/bin/python3", "-s", "-S", "-P", "-B", "/lean.py"]

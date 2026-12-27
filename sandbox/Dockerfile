# Pinned by digest so that every run uses the same interpreter.
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
# numpy is the only package. Its files are pinned by hash (one per kind of processor), and runner.py loads it before the lock, only when asked.
RUN printf 'numpy==2.5.5 --hash=sha256:cc6eb7502facce90349b4097a26821af224aaa0ab36e78304711cdb544352882 --hash=sha256:c48960d420e90cf305cb1fde0d4e6082cc90512cda87a9acf0b6e04e91cf4abe\n' > /tmp/r.txt && pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/r.txt && rm /tmp/r.txt
# The voices of speak(): Flite, open and small. They are inside the library itself, so they work after the lock and without a network.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libflite1 && rm -rf /var/lib/apt/lists/*
COPY runner.py /runner.py
USER 65534:65534
# env -i: agent code gets an empty environment. Fixed hash seed: results repeat.
# timeout: the container ends itself even if the engine has crashed.
ENTRYPOINT ["/usr/bin/timeout", "-s", "KILL", "60", "/usr/bin/env", "-i", "PYTHONHASHSEED=0", "/usr/local/bin/python3", "-s", "-S", "-P", "-B", "/runner.py"]

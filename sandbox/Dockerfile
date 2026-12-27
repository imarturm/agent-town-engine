# Pinned by digest so that every run uses the same interpreter.
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
# numpy is the only package. Its files are pinned by hash (one per kind of processor), and runner.py loads it before the lock, only when asked.
RUN printf 'numpy==2.5.5 --hash=sha256:cc6eb7502facce90349b4097a26821af224aaa0ab36e78304711cdb544352882 --hash=sha256:c48960d420e90cf305cb1fde0d4e6082cc90512cda87a9acf0b6e04e91cf4abe\n' > /tmp/r.txt && pip install --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/r.txt && rm /tmp/r.txt
# The voices of speak(): Kokoro-82M, open (Apache 2.0) and small, run by onnxruntime; espeak-ng tells it how English words sound. runner.py loads them before the lock, only when a program speaks.
RUN printf 'onnxruntime==1.32.0 --hash=sha256:4135431395c1f37de0811f452c20a8b774f51812fda6c49611ed9899bbdbeeb4 --hash=sha256:48b878f9551d465aa79ee94ecaf49a1f6b5d27f2975efa775ded374db14d0af1\n' > /tmp/r.txt && pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes -r /tmp/r.txt && rm /tmp/r.txt
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libespeak-ng1 && rm -rf /var/lib/apt/lists/*
RUN printf 'model.onnx onnx/model_quantized.onnx fbae9257e1e05ffc727e951ef9b9c98418e6d79f1c9b6b13bd59f5c9028a1478\n\
tokenizer.json tokenizer.json 77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34\n\
af_heart.bin voices/af_heart.bin d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b\n\
am_michael.bin voices/am_michael.bin 1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1\n\
af_bella.bin voices/af_bella.bin f69d836209b78eb8c66e75e3cda491e26ea838a3674257e9d4e5703cbaf55c8b\n\
am_fenrir.bin voices/am_fenrir.bin c27989f741f7ee34d273a39d8a595cc0837d35f5ced9a29b7cc162614616df43\n\
' > /tmp/v.txt && python3 -c "import hashlib, pathlib, urllib.request as u; \
d = pathlib.Path('/voices'); d.mkdir(); at = 'https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/1939ad2a8e416c0acfeecc08a694d14ef25f2231/'; \
[(d / n).write_bytes(b) for n, f, h in map(str.split, open('/tmp/v.txt')) for b in [u.urlopen(at + f).read()] if hashlib.sha256(b).hexdigest() == h or exit(n + ' is not the file it was')]" && rm /tmp/v.txt
COPY runner.py /runner.py
USER 65534:65534
# env -i: agent code gets an empty environment. Fixed hash seed: results repeat.
# timeout: the container ends itself even if the engine has crashed.
ENTRYPOINT ["/usr/bin/timeout", "-s", "KILL", "60", "/usr/bin/env", "-i", "PYTHONHASHSEED=0", "/usr/local/bin/python3", "-s", "-S", "-P", "-B", "/runner.py"]

# The browser in which agents open and play the pages they make (model_experiments/pages.py). It has no network, no rights and nothing of this computer in it.
# 3D is drawn by Mesa: the renderer inside Chromium paints far things over near ones here (seen on 26 Dec 2026, tests/test_play.py looks for it).
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends chromium libgl1-mesa-dri libegl1 libgles2 libegl-mesa0 python3-pil fonts-dejavu-core fonts-noto-color-emoji >/dev/null && rm -rf /var/lib/apt/lists/*
COPY browser.py clock.js runner.py server.py /
USER 65534:65534
ENTRYPOINT ["/usr/bin/timeout", "-s", "KILL", "1000", "/usr/bin/env", "-i", "HOME=/tmp", "PATH=/usr/bin:/bin", "/usr/bin/python3", "-s", "-B", "/browser.py"]

# The computer that agents of a run can have for themselves (model_experiments/computer.py). They are root on it and it lasts as long as their run,
# so it holds what a team needs to build large things without a network. Build it with: python -m model_experiments build-sandbox --computer
FROM python@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
      build-essential cmake ninja-build pkg-config git ripgrep jq zip unzip tmux procps less vim-tiny sqlite3 \
      nodejs npm rustc cargo golang \
      chromium libgl1-mesa-dri libegl1 libgles2 libegl-mesa0 xvfb \
      blender ffmpeg imagemagick inkscape sox fluidsynth fluid-soundfont-gm espeak-ng \
      python3-pil fonts-dejavu-core fonts-noto-color-emoji >/dev/null && rm -rf /var/lib/apt/lists/*
RUN pip install -q --no-cache-dir numpy scipy pillow matplotlib networkx trimesh shapely scikit-image soundfile pytest
RUN npm install -g --silent typescript vite esbuild three phaser cannon-es playwright-core && npm cache clean --force
ENV NODE_PATH=/usr/local/lib/node_modules
COPY computer.py /
CMD ["sleep", "infinity"]

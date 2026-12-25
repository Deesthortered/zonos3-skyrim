# ZONOS3-Mini test stand for SkyrimNet: the C++/ggml zonos3-server (CUDA) plus
# a small Python proxy that speaks SkyrimNet's OpenAI-compatible TTS dialect,
# spies on the request format and adds Russian stress marks (RUAccent).
#
#   docker build -f Dockerfile.models -o workspace/models/gguf .   # once, models
#   docker build -t deesthortered/zonos3-skyrim:0.1 .
#
# Models are copied from workspace/models, nothing is downloaded at run time.

# ---------------------------------------------------------------- build stage
FROM nvidia/cuda:12.8.1-devel-ubuntu24.04 AS build
ARG ZONOS3_COMMIT=9d9dfaae33f8b8303f22966e7b047fb976f261b2
# 86 = RTX 30xx (the laptop 3060). For RunPod add e.g. 89 (40xx/L4), 90 (H100),
# 120 (RTX 50xx / PRO Blackwell): --build-arg CUDA_ARCHS="86;89;90;120".
# Every extra architecture adds several minutes of nvcc.
ARG CUDA_ARCHS=86
ARG JOBS=4
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && \
    apt-get install -y --no-install-recommends git cmake build-essential curl ca-certificates pkg-config && \
    rm -rf /var/lib/apt/lists/*
# zyphra-textnorm (a git submodule) is Rust; cmake runs cargo for it.
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
ENV PATH=/root/.cargo/bin:$PATH

RUN git clone https://github.com/Zyphra/ZONOS3-Mini.git /src && \
    cd /src && git checkout "$ZONOS3_COMMIT" && \
    git submodule update --init --depth 1 servers/ggml/ggml third_party/zyphra-textnorm

WORKDIR /src/servers/ggml
# GGML_NATIVE=OFF: the binary must run on any x86-64 CPU (the RunPod lesson
# from whisper.cpp, SIGILL with a native build).
# --allow-shlib-undefined: libcuda.so.1 comes from the NVIDIA driver at run
# time and is not in the build image (same flag as llama.cpp's CUDA image).
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
        -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES="$CUDA_ARCHS" \
        -DCMAKE_EXE_LINKER_FLAGS="-Wl,--allow-shlib-undefined" \
        -DGGML_NATIVE=OFF -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON && \
    cmake --build build -j"$JOBS" --target zonos3-server zonos3-cli
RUN mkdir -p /out/bin /out/lib && \
    cp build/zonos3-server build/zonos3-cli /out/bin/ && \
    find build -name 'lib*.so*' -exec cp -P {} /out/lib/ \; && \
    cp -r /src/studio/dist /out/studio && \
    cp /src/LICENSE /out/LICENSE 2>/dev/null || true

# ---------------------------------------------------------------- runtime
FROM nvidia/cuda:12.8.1-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        python3 python3-venv ffmpeg libgomp1 \
        openssh-server curl ca-certificates iproute2 procps less jq bc dos2unix iptables && \
    rm -rf /var/lib/apt/lists/*

ENV VIRTUAL_ENV=/opt/venv
RUN python3 -m venv "$VIRTUAL_ENV"
ENV PATH=/opt/venv/bin:$PATH
COPY constraints.txt /tmp/constraints.txt
RUN pip install --no-cache-dir -c /tmp/constraints.txt fastapi uvicorn python-multipart

# Russian stress marks, same as chatterbox-skyrim. onnxruntime is pinned to
# 1.28.0, the last release without Microsoft's 1DS telemetry compiled in; the
# build fails if the library contains it.
RUN pip install --no-cache-dir -c /tmp/constraints.txt ruaccent==1.5.8.3 onnxruntime==1.28.0 && \
    python -c "import glob, onnxruntime as o, os, sys; libs = glob.glob(os.path.join(os.path.dirname(o.__file__), 'capi', '*.so*')); bad = [l for l in libs if b'OneCollector' in open(l, 'rb').read()]; sys.exit('onnxruntime %s contains telemetry: %s' % (o.__version__, bad) if bad else 0)"
COPY workspace/models/ruaccent /opt/ruaccent
COPY workspace/models/ruaccent-koziev /opt/venv/lib/python3.12/site-packages/ruaccent/koziev

COPY egress_guard.py /opt/venv/lib/python3.12/site-packages/egress_guard.py
RUN dos2unix /opt/venv/lib/python3.12/site-packages/egress_guard.py && \
    echo "import egress_guard" > /opt/venv/lib/python3.12/site-packages/egress_guard.pth && \
    BLOCK_EGRESS=true python -m egress_guard

COPY --from=build /out/ /opt/zonos3/
ENV PATH=/opt/zonos3/bin:$PATH \
    LD_LIBRARY_PATH=/opt/zonos3/lib
COPY workspace/models/gguf /opt/zonos3/gguf

COPY proxy.py /app/proxy.py
COPY start.sh check.sh lab.sh lines.sh init-ssh.sh /usr/local/bin/
RUN dos2unix /app/proxy.py /usr/local/bin/*.sh && chmod 755 /usr/local/bin/*.sh && \
    test -s /opt/zonos3/gguf/backbone-ptq.gguf && test -s /opt/zonos3/gguf/zac-keep2.gguf && \
    ! ldd /opt/zonos3/bin/zonos3-server | grep "not found" | grep -v "libcuda.so" && \
    ORT_DISABLE_TELEMETRY=1 RU_STRESS=acute python -c "import sys; sys.argv=['x']; import importlib.util as u; s=u.spec_from_file_location('p','/app/proxy.py'); m=u.module_from_spec(s); s.loader.exec_module(m); out=m.add_stress('Ты пришел не вовремя, путник.', 'acute'); print('[selftest] stress:', out); sys.exit(0 if '\u0301' in out else 'no stress marks')" && \
    rm -rf /root/.cache/Microsoft /tmp/.ses

ENV ZONOS3_GGUF=/opt/zonos3/gguf/backbone-ptq.gguf \
    ZONOS3_PORT=1919 \
    PROXY_PORT=7860 \
    TTS_LANGUAGE=ru \
    RU_STRESS=off \
    SPY=true \
    LOG_TEXT=false \
    BLOCK_EGRESS=true \
    ENABLE_SSH=false \
    ORT_DISABLE_TELEMETRY=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1

EXPOSE 7860 1919
ENTRYPOINT ["/usr/local/bin/start.sh"]

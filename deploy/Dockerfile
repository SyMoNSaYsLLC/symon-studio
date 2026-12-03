FROM gcc:14-trixie@sha256:f375269b730513536aa99b37f5386a39592e45e6e3fa7d29de3aa4d7610290b1 AS gcc
RUN mkdir /gomp && cp -L "$(gcc -print-file-name=libgomp.so.1)" /gomp/libgomp.so.1
FROM nvidia/cuda:13.0.2-runtime-ubuntu24.04@sha256:121b25126d81cddeae4c048aa46e94050514ca6b8609a124027b38073e7ef4b6 AS cuda
FROM python:3.14.7-slim-trixie@sha256:7bf6c3111fe094f8ee1a1cbcdc63c4cfb345b0e3df42d5aa9a90b3b4b022ab6d AS base
WORKDIR /studio
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY LICENSE ./
COPY runtime/ runtime/

FROM base AS engine
ADD --checksum=sha256:54a124a7c6b968b1f9f0938edcc6f218fdd83da9f646dba0b333e5b09d3a7afa https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Runtime-Artifacts/releases/download/llm-engine-619b918f/symoneural-llm-engine-619b918f.tar.gz /tmp/engine.tar.gz
RUN mkdir /opt/symon && tar -xzf /tmp/engine.tar.gz -C /opt/symon && rm /tmp/engine.tar.gz && echo '619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a  /opt/symon/bin/symoneural-llm' | sha256sum -c -
COPY --from=cuda /usr/local/cuda-13.0/targets/x86_64-linux/lib/ /opt/cuda/
COPY --from=gcc /gomp/ /opt/openmp/
ENV LD_LIBRARY_PATH=/opt/symon/bin:/opt/cuda:/opt/openmp:/usr/local/nvidia/lib64:/usr/lib/wsl/lib
ENTRYPOINT ["python","-m","runtime.container_model"]

FROM base AS api
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock
COPY studio_app/ studio_app/
COPY services/__init__.py services/__init__.py
COPY services/connectors/__init__.py services/connectors/client.py services/connectors/stdio.py services/connectors/mcp-LICENSE.txt services/connectors/
COPY web/ web/
ENTRYPOINT ["python","-m","studio_app.container_api"]

FROM nginx:stable-alpine@sha256:0616b208d25086f7a903e993626c56193787307fec4423bf7d3ce77194d2b1c5 AS web
COPY deploy/nginx.conf /etc/nginx/nginx.conf
COPY web/ /srv/studio/web/
ENTRYPOINT ["nginx","-g","daemon off;"]

FROM ghcr.io/astral-sh/uv:0.9.27@sha256:143b40f4ab56a780f43377604702107b5a35f83a4453daf1e4be691358718a6a AS uv

FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 podgen \
    && useradd --no-log-init --uid 10001 --gid 10001 --no-create-home --home-dir /tmp podgen

COPY pyproject.toml uv.lock ./
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache

ENV PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_CPU_COUNT=2 \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false \
    ORT_DISABLE_TELEMETRY=1 PODGEN_SEARCH_CACHE=/models HOME=/tmp

ENV TIKTOKEN_CACHE_DIR=/app/tokenizers
RUN python -c "import tiktoken; tiktoken.get_encoding('o200k_base')" && chmod -R a+rX "$TIKTOKEN_CACHE_DIR"

COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY src/podgen/ ./src/podgen/
ARG REVISION
LABEL org.opencontainers.image.revision=$REVISION
USER 10001:10001
CMD ["python", "-m", "podgen.web_cli", "--help"]

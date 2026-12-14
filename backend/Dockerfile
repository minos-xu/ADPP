FROM python:3.12 AS uv_dist

# Use Astral's PyPI wheel so the build can reuse the Python base layer and skip GHCR.
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip --isolated --disable-pip-version-check install \
        --index-url https://pypi.org/simple --no-deps --only-binary=:all: \
        --prefix /opt/uv uv==0.11.18 \
    && install -m 0755 /opt/uv/bin/uv /opt/uv/bin/uvx /

FROM python:3.12

ENV PYTHONUNBUFFERED=1

# Install uv
COPY --from=uv_dist /uv /uvx /bin/

# Compile bytecode
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#compiling-bytecode
ENV UV_COMPILE_BYTECODE=1

# uv Cache
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#caching
ENV UV_LINK_MODE=copy

WORKDIR /app/

# Place executables in the environment at the front of the path
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#using-the-environment
ENV PATH="/app/.venv/bin:$PATH"

# Install dependencies
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#intermediate-layers
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,from=uv_dist,target=/uv-dist \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    if [ -d /uv-dist/uv-cache ]; then cp -a /uv-dist/uv-cache/. /root/.cache/uv/; fi \
    && uv sync --frozen --no-install-workspace --package app

COPY ./backend/scripts /app/backend/scripts

COPY ./backend/pyproject.toml ./backend/alembic.ini /app/backend/

COPY ./backend/app /app/backend/app

# Sync the project
ARG ADPP_INSTALL_RAG_LOCAL=0
# Ref: https://docs.astral.sh/uv/guides/integration/docker/#intermediate-layers
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,from=uv_dist,target=/uv-dist \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    if [ -d /uv-dist/uv-cache ]; then export UV_OFFLINE=1; fi \
    && if [ "$ADPP_INSTALL_RAG_LOCAL" = "1" ]; then \
        uv sync --frozen --package app --extra rag-local; \
    else uv sync --frozen --package app; fi

RUN useradd --create-home --uid 10001 appuser \
    && install -d -o appuser -g appuser /data/documents

WORKDIR /app/backend/

CMD ["fastapi", "run", "--workers", "4", "app/main.py"]

# One image recipe for every Python service in the uv workspace.
#   docker build -f infrastructure/docker/python.Dockerfile --build-arg APP_PACKAGE=scai .
# APP_PACKAGE: scai | scai_ai_engine | scai_workflow_worker | scai_document_worker
ARG PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.13-slim

FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /bin/uv
ARG APP_PACKAGE
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src

# Dependencies first (cached until a lockfile or project file changes).
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/ai-engine/pyproject.toml apps/ai-engine/pyproject.toml
COPY apps/workflow-worker/pyproject.toml apps/workflow-worker/pyproject.toml
COPY apps/document-worker/pyproject.toml apps/document-worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package "${APP_PACKAGE}"

# Then the workspace sources, installed as regular (non-editable) packages.
COPY apps/api/src apps/api/src
COPY apps/ai-engine/src apps/ai-engine/src
COPY apps/workflow-worker/src apps/workflow-worker/src
COPY apps/document-worker/src apps/document-worker/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package "${APP_PACKAGE}"

FROM ${PYTHON_IMAGE} AS runtime
# The app runs from the prebuilt virtualenv; installers in the base image are unused attack surface
# (and carry their own vendored dependencies that scanners flag).
RUN rm -rf /usr/local/lib/python3.*/site-packages/pip /usr/local/lib/python3.*/site-packages/pip-*.dist-info \
      /usr/local/lib/python3.*/ensurepip /usr/local/bin/pip /usr/local/bin/pip3* \
 && groupadd --system --gid 10001 scai && useradd --system --uid 10001 --gid scai --no-create-home scai
COPY --from=build --chown=scai:scai /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
USER scai

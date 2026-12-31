FROM python:3.12-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /srv
# Dependencies are a separate layer, so source edits do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

FROM python:3.12-slim-trixie
RUN useradd --system --no-create-home labflow
WORKDIR /srv
COPY --from=build /srv/.venv .venv
COPY app app
COPY migrations migrations
COPY --from=results *.json results/
# A new volume that is mounted here takes over the owner of the folder.
RUN install -d -o labflow /var/lib/labflow/uploads
ENV PATH=/srv/.venv/bin:$PATH PYTHONUNBUFFERED=1 LABFLOW_UPLOAD_DIR=/var/lib/labflow/uploads \
    LABFLOW_RESULTS_DIR=/srv/results
USER labflow
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.15.2-slim@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928 AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VOICEGUARD_DB_PATH=/data/voiceguard.sqlite3 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --require-hashes --requirement requirements.txt
COPY src ./src
RUN useradd --create-home --uid 10001 appuser && mkdir -p /data && chown appuser:appuser /data

USER appuser
EXPOSE 8000
CMD ["uvicorn", "voiceguard.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS verify
USER root
COPY requirements-dev.txt ./requirements-dev.txt
RUN pip install --no-cache-dir --require-hashes --requirement requirements-dev.txt
COPY --chown=appuser:appuser tests ./tests
COPY --chown=appuser:appuser eval ./eval
USER appuser
CMD ["sh", "-c", "pytest -q && python -m voiceguard.evaluation && python -m voiceguard.demo"]

FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Africa/Tunis

RUN apt-get update && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY cloud/requirements.txt cloud/requirements.txt
RUN pip install --no-cache-dir -r cloud/requirements.txt

COPY core ./core
COPY tools ./tools
COPY cloud ./cloud
COPY config.yaml ./config.yaml

CMD exec uvicorn cloud.app:app --host 0.0.0.0 --port ${PORT:-8080}

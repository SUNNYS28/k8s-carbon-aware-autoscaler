# controller/Dockerfile
FROM python:3.12-slim AS builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
RUN useradd -m -u 1000 appuser
WORKDIR /app
COPY --from=builder /install /usr/local
COPY policy.py main.py ./
USER appuser

# Metrics port
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/metrics')"

ENV CONTROLLER_LOOP_INTERVAL_SECONDS=60
ENV CONTROLLER_MIN_REPLICAS=1
ENV CONTROLLER_MAX_REPLICAS=10

CMD ["python3", "main.py"]

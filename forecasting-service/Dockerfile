# forecasting-service/Dockerfile
FROM python:3.12-slim AS builder

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim

RUN useradd -m -u 1000 appuser
WORKDIR /app
COPY --from=builder /install /usr/local
COPY forecaster.py prometheus_helper.py serve.py ./

USER appuser
EXPOSE 8001

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8001/health')"

ENV PORT=8001
ENV FORECAST_HORIZON_MINUTES=10
ENV PROMETHEUS_URL=http://prometheus-operated.monitoring.svc.cluster.local:9090

CMD ["python3", "-m", "uvicorn", "serve:app", "--host", "0.0.0.0", "--port", "8001"]

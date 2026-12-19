FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

ENV TZ=Asia/Taipei \
    PYTHONUNBUFFERED=1 \
    ENABLE_WINDOWS_TOAST=false \
    WEB_HOST=0.0.0.0 \
    PORT=8765

COPY scraper.py storage.py notifier.py web_ui.py monitor.py config.example.json ./
RUN mkdir -p /app/data

EXPOSE 8765

CMD ["python", "monitor.py", "--web", "--no-browser", "--host", "0.0.0.0"]

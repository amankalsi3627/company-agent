# Two images from one file. Render builds the last one (web) by default.
#   docker build --target worker -t company-agent-worker .
#   docker build --target web -t company-agent-web .

FROM mcr.microsoft.com/playwright/python:v1.63.0-noble AS worker
WORKDIR /app
COPY requirements-worker.txt .
RUN pip install --no-cache-dir -r requirements-worker.txt
COPY agent agent
USER pwuser
ENTRYPOINT ["python", "-m", "agent.pipeline"]

FROM python:3.12-slim AS web
WORKDIR /app
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt
COPY agent agent
COPY web web
RUN useradd --create-home app
USER app
ENV PORT=8000
CMD ["sh", "-c", "exec uvicorn web.app:app --host 0.0.0.0 --port $PORT"]

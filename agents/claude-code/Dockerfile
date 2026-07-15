# A keyless Claude Code container. The claude-agent-sdk wheel bundles the
# Claude Code CLI, so no Node.js install is needed. There is no provider key
# anywhere in this image or its environment — see docker-compose.yml.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY agent.py .
EXPOSE 8000
CMD ["uvicorn", "agent:app", "--host", "0.0.0.0", "--port", "8000"]

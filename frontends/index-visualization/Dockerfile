FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /workspace/frontends/index-visualization
RUN pip install --no-cache-dir numpy==2.2.6
COPY server.py .
COPY static/ static/
USER 65534:65534
CMD ["python", "server.py"]

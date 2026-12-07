FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /workspace/frontends/index-visualization
RUN pip install --no-cache-dir numpy==2.2.6 jsonschema==4.26.0 PyYAML==6.0.3
COPY frontends/index-visualization/server.py .
COPY app/ /workspace/app/
ENV PYTHONPATH=/workspace
COPY frontends/index-visualization/static/ static/
USER 65534:65534
CMD ["python", "server.py"]

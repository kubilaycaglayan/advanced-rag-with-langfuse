FROM python:3.12-slim
ARG GIT_REVISION=unknown
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/model-cache
ENV GIT_REVISION=${GIT_REVISION}
WORKDIR /workspace
COPY app/requirements.txt /workspace/app/requirements.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && pip install --no-cache-dir -r app/requirements.txt
# Optional CPU inference backend for retrieval experiments.
ARG INSTALL_ONNX=false
RUN if [ "$INSTALL_ONNX" = true ]; then \
        pip install --no-cache-dir onnxruntime==1.32.0 onnx==1.24.0 optimum-onnx==0.1.0; \
    fi
COPY app/ /workspace/app/
COPY pipelines.md pipelines.sha256 /workspace/
COPY tests/ /workspace/tests/
COPY corpora/millennium/corpus.yaml corpora/millennium/QA.csv corpora/millennium/answer-facts.json /workspace/corpora/millennium/
COPY Dockerfile compose.yaml .dockerignore /workspace/
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

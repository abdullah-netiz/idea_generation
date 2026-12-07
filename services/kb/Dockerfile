# M6 Knowledge Base image. Build from the REPOSITORY ROOT:
#   docker build -f services/kb/Dockerfile --build-arg SERVICE=kb -t idea-gen-kb:<sha> .
# Multi-stage, pinned base, non-root user. Both models are downloaded at BUILD time into
# /app/models-cache so pods never need internet access (HF_HUB_OFFLINE=1 at runtime).
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=kb
COPY libs/ /libs/
COPY services/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --default-timeout=120 --retries=5 --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=kb
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE} \
    HF_HOME=/app/models-cache \
    SENTENCE_TRANSFORMERS_HOME=/app/models-cache \
    TOKENIZERS_PARALLELISM=false
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY config/ ./config/
COPY rubrics/ ./rubrics/
COPY prompts/ ./prompts/
# download both models once, at build time
RUN python -c "from sentence_transformers import SentenceTransformer, CrossEncoder; \
SentenceTransformer('BAAI/bge-small-en-v1.5', device='cpu'); \
CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2', device='cpu')" \
    && chown -R 10001:10001 /app/models-cache
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
COPY services/${SERVICE}/alembic.ini ./alembic.ini
COPY services/${SERVICE}/alembic/ ./alembic/
COPY services/${SERVICE}/src/ ./src/
USER 10001
EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]

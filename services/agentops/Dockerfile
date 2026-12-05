# M13 agentops. Build from the REPOSITORY ROOT:
#   docker build -f services/agentops/Dockerfile --build-arg SERVICE=agentops \
#     --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t idea-gen-agentops:<sha> .
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=agentops
COPY libs/ /libs/
COPY services/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=agentops
ARG GIT_SHA=unknown
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE} GIT_SHA=${GIT_SHA} \
    TRACE_DIR=/data/traces
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /data/traces /data/registry /data/drift \
    && chown -R 10001:10001 /data
WORKDIR /app
COPY --from=build /install /usr/local
COPY config/ ./config/
COPY rubrics/ ./rubrics/
COPY prompts/ ./prompts/
COPY services/${SERVICE}/src/ ./src/
USER 10001
EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]

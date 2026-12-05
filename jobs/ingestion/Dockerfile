# M6i ingestion Job image (no torch: embeddings come from kb POST /embed). Build from REPO ROOT:
#   docker build -f jobs/ingestion/Dockerfile --build-arg SERVICE=ingestion -t idea-gen-ingestion:<sha> .
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=ingestion
COPY libs/ /libs/
COPY jobs/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=ingestion
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE} DATA_DIR=/data
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY config/ ./config/
COPY jobs/${SERVICE}/src/ ./src/
USER 10001
CMD ["python", "-m", "src.run"]

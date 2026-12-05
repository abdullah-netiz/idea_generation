# Evaluation job (image idea-gen-evaluation). Build from the REPOSITORY ROOT:
#   docker build -f jobs/evaluation/Dockerfile --build-arg SERVICE=evaluation \
#     --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t idea-gen-evaluation:<sha> .
# Run: python -m src.run  (writes /app/eval/results/eval-<sha>.json; mount a volume there)
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=evaluation
COPY libs/ /libs/
COPY jobs/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=evaluation
ARG GIT_SHA=local
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE} GIT_SHA=${GIT_SHA}
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY config/ ./config/
COPY eval/labelled/ ./eval/labelled/
COPY jobs/${SERVICE}/src/ ./src/
RUN mkdir -p /app/eval/results && chown -R 10001:10001 /app/eval/results
USER 10001
CMD ["python", "-m", "src.run"]

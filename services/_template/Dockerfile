# Service image template. Build from the REPOSITORY ROOT:
#   docker build -f services/<name>/Dockerfile --build-arg SERVICE=<name> -t idea-gen-<name>:<sha> .
# Multi-stage, pinned base, non-root user, only runtime files in the final image.
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=_template
COPY libs/ /libs/
COPY services/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=_template
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE}
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build /install /usr/local
COPY config/ ./config/
COPY rubrics/ ./rubrics/
COPY prompts/ ./prompts/
COPY services/${SERVICE}/src/ ./src/
USER 10001
EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]

# M4 Scouts image. Build from the REPOSITORY ROOT:
#   docker build -f services/scouts/Dockerfile --build-arg SERVICE=scouts -t idea-gen-scouts:<sha> .
# The same image runs the API (uvicorn) and the CronJobs (python -m src.cli run --source X).
FROM python:3.12.8-slim AS build
WORKDIR /build
ARG SERVICE=scouts
COPY libs/ /libs/
COPY services/${SERVICE}/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt /libs/contracts /libs/common

FROM python:3.12.8-slim
ARG SERVICE=scouts
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE} DATA_DIR=/data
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

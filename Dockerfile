FROM python:3.12

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

COPY . /app

RUN pip install --no-cache-dir -r requirements.txt

ARG APPLICATION_ENVIRONMENT

ENV APPLICATION_ENVIRONMENT=${APPLICATION_ENVIRONMENT}
ENV FLASK_RUN_HOST 0.0.0.0

EXPOSE 5000
EXPOSE 8000

CMD ["python", "__main__.py"]

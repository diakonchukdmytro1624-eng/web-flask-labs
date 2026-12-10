# Образ Flask-застосунку (ЛР9). Базовий образ можна замінити під час збирання:
#   docker build --build-arg BASE_IMAGE=... -t flask-app:lab9 .
ARG BASE_IMAGE=docker.io/library/python:3.12-slim
FROM ${BASE_IMAGE}

WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PORT=5000
ENV PYTHONUNBUFFERED=1
EXPOSE 5000
CMD ["python", "app.py"]

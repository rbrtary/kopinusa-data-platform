# Image Python bersama untuk: seed (generator), etl, rt-processor, pos-simulator, dashboard
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Jakarta
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Container berjalan sebagai user biasa (UID host), jadi kode harus bisa dibaca semua user
RUN chmod -R a+rX /app

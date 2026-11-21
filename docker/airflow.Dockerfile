# Image orkestrasi KopiNusa: Apache Airflow 3.3.2 + interpreter pipeline.
# Dibangun dari python:3.12-slim (sama dengan image kopinusa-python) agar versi Python seragam.
FROM python:3.12-slim

ARG AIRFLOW_VERSION=3.3.2
ARG PYTHON_VERSION=3.12
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Jakarta \
    AIRFLOW_HOME=/opt/airflow \
    PATH=/opt/airflow-venv/bin:$PATH

# 1) Airflow di virtualenv sendiri, dikunci dengan "constraints" resmi Apache Airflow
#    (daftar versi seluruh dependensi yang sudah diuji bersama untuk rilis ini).
RUN python -m venv /opt/airflow-venv \
 && /opt/airflow-venv/bin/pip install --no-cache-dir "apache-airflow[postgres]==${AIRFLOW_VERSION}" \
      --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt"

# 2) Dependensi pipeline KopiNusa (requirements.txt yang sama dengan image kopinusa-python) di
#    virtualenv terpisah: versi pandas/numpy dsb. milik pipeline tidak bentrok dengan milik Airflow.
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/kopinusa-venv \
 && /opt/kopinusa-venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

# Container berjalan dengan UID host (agar berkas datalake/ tetap milik user laptop),
# jadi AIRFLOW_HOME harus bisa ditulisi user tersebut.
# /etc/passwd bisa ditulisi grup 0 agar start.sh dapat mendaftarkan UID host sebagai user "airflow".
RUN mkdir -p /opt/airflow && chmod 777 /opt/airflow && chmod g+w /etc/passwd
COPY airflow/start.sh /usr/local/bin/kopinusa-airflow-start
RUN chmod 755 /usr/local/bin/kopinusa-airflow-start

WORKDIR /opt/airflow
EXPOSE 8080
CMD ["kopinusa-airflow-start"]

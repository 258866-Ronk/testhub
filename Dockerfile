FROM python:3.12-slim
WORKDIR /opt/testhub
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-mysql.txt PyYAML \
    && useradd -m runner && mkdir data && chown runner data
COPY testhub ./testhub
COPY server.py smoke_test.py ./
USER runner
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TESTHUB_BIND=0.0.0.0
CMD ["python", "server.py", "--no-cron"]

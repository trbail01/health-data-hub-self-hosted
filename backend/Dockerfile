FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY requirements.lock build-requirements.lock LICENSE ./
COPY runtime.py init_database.py smoke_test.py ./
RUN pip install --no-cache-dir -r requirements.lock -r build-requirements.lock \
    && pip install --no-cache-dir --no-deps --no-build-isolation . \
    && pip check \
    && groupadd --gid 10001 healthhub \
    && useradd --uid 10001 --gid healthhub --no-create-home healthhub
USER 10001:10001
ENTRYPOINT ["python", "/app/runtime.py"]
EXPOSE 8000
CMD ["uvicorn", "health_data_hub.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers", "--no-access-log"]

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock LICENSE ./
RUN pip install --no-cache-dir -r requirements.lock \
    && groupadd --gid 10001 analytics \
    && useradd --uid 10001 --gid analytics --no-create-home analytics \
    && mkdir /reports /state \
    && chown analytics:analytics /reports /state
COPY generate_running_report.py ./
COPY running_report/ ./running_report/
COPY runtime.py schedule.py ./
USER 10001:10001
ENTRYPOINT ["python", "/app/runtime.py"]
CMD ["python", "generate_running_report.py", "--output", "/reports/index.html"]

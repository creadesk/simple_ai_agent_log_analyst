FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OBJECT_STORAGE_LOCAL_ROOT=/data/objects
WORKDIR /app
COPY pyproject.toml README.md ./
COPY config ./config
COPY apps ./apps
COPY services ./services
COPY manage.py ./
COPY docker_entrypoint.py ./docker_entrypoint.py
RUN pip install --no-cache-dir . \
    && DJANGO_SECRET_KEY=build-only-static-secret python manage.py collectstatic --noinput \
    && DJANGO_SECRET_KEY=build-only-static-secret python manage.py help --commands | grep -Fxq bootstrap_superuser \
    && groupadd --gid 10001 itla \
    && useradd --uid 10001 --gid itla --no-create-home --home-dir /app --shell /usr/sbin/nologin itla \
    && mkdir -p /data/objects /app/logs \
    && chown -R 10001:10001 /data /app/logs
USER itla:itla
EXPOSE 8000
STOPSIGNAL SIGTERM
CMD ["python", "/app/docker_entrypoint.py"]

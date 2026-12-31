FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --require-hashes -r requirements.txt && pip uninstall -y pip
COPY manage.py ./
COPY nucleo/ nucleo/
COPY adaptadores/ adaptadores/
COPY proyecto/ proyecto/
COPY operacion/ operacion/
RUN DJANGO_SECRET_KEY=construccion POSTGRES_PASSWORD=x python manage.py collectstatic --noinput \
 && groupadd -g 10001 app && useradd -u 10001 -g app -M -s /usr/sbin/nologin app \
 && install -d -o app -g app /fotos
ENV FOTOS_RUTA=/fotos
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s CMD ["python", "-c", "import urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/salud/', headers={'Host': 'localhost'}), timeout=4)"]
CMD ["gunicorn", "proyecto.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "8", "--access-logfile", "-"]

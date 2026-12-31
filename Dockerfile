FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PASTA_FOTOS=/dados/fotos
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m erp && mkdir -p /dados/fotos && chown -R erp /dados
USER erp
VOLUME /dados
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/saude', timeout=4)"
CMD ["sh", "-c", "python -m alembic upgrade head && python -m app.scripts.criar_admin && exec gunicorn wsgi:app"]

FROM python:3.12-slim

ARG VERSION=dev
LABEL org.opencontainers.image.source="https://github.com/jgondellier/pea-tracker" \
      org.opencontainers.image.description="Suivi de PEA : positions, frais, gains, signaux, rapport mail" \
      org.opencontainers.image.version="${VERSION}"

ENV APP_VERSION=${VERSION} \
    TZ=Europe/Paris \
    PEA_DATA_DIR=/srv/data \
    PYTHONUNBUFFERED=1

WORKDIR /srv
# Versions exactes et empreintes vérifiées : un paquet modifié sur PyPI ferait échouer la construction
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY .streamlit/ /srv/app/.streamlit/
COPY app/ /srv/app/
COPY VERSION /srv/VERSION

WORKDIR /srv/app
EXPOSE 8501
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')" || exit 1
ENTRYPOINT ["python", "/srv/app/entrypoint.py"]
CMD ["streamlit", "run", "app.py"]

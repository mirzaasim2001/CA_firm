FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Tesseract for OCR of scanned statements. eng only - Indian bank statements are
# in English; add tesseract-ocr-hin etc. if you need other scripts.
RUN apt-get update \
    && apt-get install --no-install-recommends -y \
       tesseract-ocr \
       tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# Installed before the app so dependency layers cache across code edits.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN mkdir -p /srv/storage

EXPOSE 8000

# --reload pairs with the bind mount in infra/docker-compose.yml. Drop both for
# production and put this behind a real process manager.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# Bot worker image (Railway). Build: docker build -t tahlilchi .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libzbar0: pyzbar QR decoding (zxing-cpp comes from pip). libglib2.0-0: needed by OpenCV on slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libzbar0 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && playwright install --with-deps chromium   # fiscal check renders the soliq.uz page

COPY core ./core
COPY bot ./bot

# Long polling: no port to expose. Run exactly one replica per bot token.
CMD ["python", "-m", "bot.main"]

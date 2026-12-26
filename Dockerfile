FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    KMP_DUPLICATE_LIB_OK=TRUE \
    ATU_BACKEND_PATH=/app/vendor/atu-backend \
    STORAGE_BACKEND=local

# System libraries: FFmpeg (Video Studio), ImageMagick (Wand export), OpenCV/MediaPipe runtime libs,
# fonts used for sheet previews and video titles.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        imagemagick \
        libgl1 \
        libglib2.0-0 \
        libsm6 \
        libxext6 \
        libxrender1 \
        libgomp1 \
        fonts-dejavu-core \
        fonts-liberation \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU builds of PyTorch keep the image small (no GPU on the host).
RUN pip install --upgrade pip \
    && pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt ./
# onnxruntime-gpu needs CUDA libraries that are not on a CPU host; use the CPU runtime instead.
RUN sed -i 's/^onnxruntime-gpu.*$/onnxruntime/' requirements.txt \
    && pip install -r requirements.txt

COPY . .

RUN mkdir -p /app/storage /app/var && chmod +x /app/scripts/docker-entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]

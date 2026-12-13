FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MOCK_LLM=true \
    EMBEDDINGS=hash \
    KB_CLIENT=mcp \
    QDRANT_PATH=/app/data/qdrant_local \
    CHECKPOINT_DB=/app/data/checkpoints/bidops.sqlite \
    OUTPUT_DIR=/app/data/output \
    KB_DIR=/app/knowledge_base \
    COLLECTION_NAME=bfsi_reference_arch

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 \
        libgomp1 \
        libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --upgrade pip && \
    pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
    pip install -r requirements.txt

COPY backend ./backend
COPY mcp_server ./mcp_server
COPY knowledge_base ./knowledge_base

RUN mkdir -p /app/data/qdrant_local /app/data/checkpoints /app/data/output

EXPOSE 8000

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

# 🚀 Production Deployment Guide

This guide covers deployment scenarios. The unreleased Phase 7 candidate is not yet production-qualified. Use the accepted [single-owner reference contract](releases/phase7/SUPPORT_MATRIX.md): FAISS, one owner/worker, authenticated PostgreSQL, Redis on/off; Qdrant experimental. Chroma configuration is refused. Multi-worker and scale-out tenant serving is unsupported; full operational qualification is Stage 08.

## Recovery before admitting traffic

Use the current source candidate's [whole-deployment encrypted snapshot procedure](releases/phase7/RECOVERY_RUNBOOK.md), [activation supplement](releases/phase7/RECOVERY_ACTIVATION_QUALIFICATION.md), [near-cap qualification](releases/phase7/RECOVERY_FINAL_QUALIFICATION.md), and [pending-mutation reconciliation](releases/phase7/PENDING_MUTATION_RECOVERY.md). These are not available by implication in earlier immutable wheels. The managed reference lane requires a stopped exclusive owner, separate migration/runtime roles, explicit privileged maintenance credentials, protected local staging and separate snapshot-key custody. Retain the exact previous package/lock/config and immutable verified off-host backup. A new restore remains fenced until independent verification and fresh activation; never clear marker files manually. Check actual configured application health and scoped auth/query/citation canaries before admitting traffic. Restore the previous package and its compatible snapshot into a fresh environment for rollback, never an in-place schema downgrade. Record post-upgrade write loss/reconciliation explicitly.

Measured recovery used synthetic fixtures with 10 tenants, 1000 source IDs, 2000 chunks and a near-1-GiB encrypted archive; the reference RTO target is 900 seconds, with last completed verified snapshot as backup RPO. ASGI in-process and deterministic model canaries are not production network or provider performance. Real host storage/power loss, tenant-only restore and Qdrant recovery are not certified. Keep authorized original source files separately; temporary uploads do not constitute an original-source archive.

---

## 1. Deployment Architecture

```text
               Internet / Clients
                       ↓
         Reverse Proxy (Nginx / Cloudflare)
         - SSL/TLS Termination
         - Client IP Forwarding (X-Forwarded-For)
         - Request Buffering
                       ↓
         ASGI Application Server (Uvicorn)
         - One serving owner / one worker
         - FastAPI Application Instance
         - Edge protection: trusted proxies, CORS allowlist,
           rate limits, request size limit
                       ↓
         Persistent Storage & Databases
         - ./data/vector_store (FAISS index files)
         - ./cache/sentence_transformers (Downloaded models)
         - Redis Server (Optional L2 Cache)
```

---

## 2. Server Prerequisites & Environment

- **Operating System**: Linux local reference deployment (Ubuntu 22.04+); native Windows is a development lane
- **Python**: 3.11.5 through 3.12
- **Memory**:
  - Minimum: 4 GB RAM (with SentenceTransformers e5-small-v2 on CPU)
  - Recommended: 8 GB+ RAM for high-concurrency ingestion and vector search
- **Disk**: 10 GB+ SSD storage for vector stores and cached embeddings

### Environment Variables (`.env`)

Create a production `.env` file based on `env.example`:

```env
# Server Binding
HOST=0.0.0.0
PORT=8000
WORKERS=1
RELOAD=false

# LLM Configuration
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=replace-with-your-openai-api-key
LLM_TEMPERATURE=0.3
LLM_TIMEOUT=60.0

# Embedding Configuration
EMBED_PROVIDER=sentence_transformers
EMBED_MODEL=intfloat/e5-small-v2
EMBED_BATCH_SIZE=64

# Vector Store
VECTOR_STORE_DEFAULT_STORE=faiss
VECTOR_STORE_PERSIST_PATH=./data/vector_store

# Security & Limits
SECURITY_RATE_LIMIT_REQUESTS=60
SECURITY_RATE_LIMIT_WINDOW=60
SECURITY_MAX_FILE_SIZE_MB=50
# Edge protection (docs/features/edge-protection/README.md)
SECURITY_TRUSTED_PROXIES=127.0.0.1
SECURITY_RATE_LIMIT_STORAGE_URL=redis://localhost:6379/1
SECURITY_CORS_ALLOWED_ORIGINS=https://app.example.com

# Caching & Redis (Optional)
ENABLE_REDIS=false
REDIS_URL=redis://localhost:6379/0
CACHE_TTL=3600

# Logging
LOG_LEVEL=INFO
```

---

## 3. Running with Uvicorn / Gunicorn

### Direct Uvicorn Execution

```bash
# Activate virtual environment
source venv/bin/activate

# Launch one reference serving worker
uvicorn ragbot.api.app:app \
  --host 0.0.0.0 \
  --port 8000 \
  --workers 1 \
  --access-log \
  --no-proxy-headers
```

> **Edge protection:** the application trusts forwarded headers only from the proxies listed in `SECURITY_TRUSTED_PROXIES` (for Nginx on the same host, `127.0.0.1`). Always start uvicorn with `--no-proxy-headers`, and never use `--forwarded-allow-ips='*'`: it lets every client choose its own address. `python main.py` and the Docker image already turn off uvicorn proxy headers.

### Systemd Service Configuration (`ragbot.service`)

Create `/etc/systemd/system/ragbot.service`:

```ini
[Unit]
Description=RAGBot FastAPI Backend Server
After=network.target

[Service]
User=ragbot
Group=ragbot
WorkingDirectory=/opt/ragbot
EnvironmentFile=/opt/ragbot/.env
ExecStart=/opt/ragbot/venv/bin/uvicorn ragbot.api.app:app --host 0.0.0.0 --port 8000 --workers 1 --no-proxy-headers
Restart=always
RestartSec=5
KillSignal=SIGTERM
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
```

Enable and start the service:
```bash
sudo systemctl daemon-reload
sudo systemctl enable ragbot
sudo systemctl start ragbot
```

---

## 4. Reverse Proxy Setup (Nginx)

Place Nginx in front of Uvicorn for SSL termination, request buffering, and large file streaming:

```nginx
server {
    listen 80;
    server_name ragbot.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name ragbot.example.com;

    ssl_certificate /etc/letsencrypt/live/ragbot.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ragbot.example.com/privkey.pem;

    # Document upload limits
    client_max_body_size 60M;
    client_body_timeout 120s;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Keepalive and timeouts
        proxy_http_version 1.1;
        proxy_connect_timeout 60s;
        proxy_read_timeout 120s;
        proxy_send_timeout 60s;
    }

    # Direct access to health checks without buffering
    location /health {
        proxy_pass http://127.0.0.1:8000/health;
        proxy_buffering off;
    }
}
```

With this Nginx setup, set `SECURITY_TRUSTED_PROXIES=127.0.0.1` so that the service uses the client address that Nginx reports. Keep `client_max_body_size` a little above `SECURITY_MAX_FILE_SIZE_MB` (60M for 50 MB). If the service runs in a container behind a proxy container, trust only the proxy container's own address, and do not publish port 8000 on the host.

---

## 5. Docker Deployment

### Dockerfile Deployment

Build and run using Docker:

```bash
# Build image
docker build -t tenant-rag:latest .

# Run container
docker run -d \
  --name tenant-rag \
  -p 8000:8000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/logs:/app/logs \
  -v $(pwd)/cache:/home/appuser/.cache/huggingface \
  --env-file .env \
  tenant-rag:latest
```

### Docker Compose

```yaml
version: '3.8'

services:
  tenant-rag:
    build: .
    container_name: tenant-rag
    restart: unless-stopped
    ports:
      - "8000:8000"
    env_file:
      - .env
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
      - ./cache:/home/appuser/.cache/huggingface
      - ./plugins:/app/plugins
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/api/v1/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s

  # Optional Qdrant Vector DB
  # qdrant:
  #   image: qdrant/qdrant:latest
  #   ports:
  #     - "6333:6333"
  #   volumes:
  #     - ./data/qdrant:/qdrant/storage
```

---

## 6. Known Production Boundaries & Limitations

1. **Rate Limiting Across Workers and Instances**:
   Counters are local to the single process without shared rate-limit storage. Redis-backed counters do not authorize a multi-worker tenant-serving topology. Redis outage behavior is qualified separately in later runtime gates.
2. **FAISS Concurrency Model**:
   `FAISSVectorStore` handles thread-safe and async-safe concurrent access via an in-process class-level `async_lock`. It is ideal for single-node deployments. If horizontal multi-server autoscaling is needed, use a dedicated vector database server such as **Qdrant**.
3. **Hardware Isolation in CI/CD**:
   Always execute automated testing and validation with CPU isolation variables:
   ```bash
   CUDA_VISIBLE_DEVICES="" TORCH_DEVICE="cpu" pytest -o addopts=''
   ```

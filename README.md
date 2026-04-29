# 🔍 Sherlock Web GUI

A clean, cloud-deployable web interface for the open-source
[Sherlock](https://github.com/sherlock-project/sherlock) OSINT tool — search
400+ social networks for a username in one click.

> **Authorized & Public OSINT use only.** Misuse may violate platform ToS and
> local laws. The operator accepts no liability for misuse.

---

## Features

| Feature | Detail |
|---|---|
| Multi-username scan | Up to 10 usernames per run |
| Live progress | Polling-based progress bar |
| Results table | Platform, status, clickable URL |
| Filter | Found / Not Found / All |
| Export | CSV and JSON downloads |
| Rate limiting | 5 requests / 60 s per IP |
| No shell injection | Strict input validation |
| Timeout control | 10–120 s per-site timeout |

---

## Project Structure

```
sherlock-web/
├── backend/
│   ├── main.py            # FastAPI app
│   └── requirements.txt
├── frontend/
│   └── static/
│       └── index.html     # Full SPA (vanilla JS)
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
└── README.md
```

---

## Quick Start (Docker — recommended)

```bash
# 1. Clone this repo
git clone https://github.com/YOUR_ORG/sherlock-web.git
cd sherlock-web

# 2. Build & run
docker compose up --build

# 3. Open browser
open http://localhost:8000
```

> First build takes ~2 min (downloads Sherlock and deps). Subsequent starts
> are instant.

---

## Local Dev (without Docker)

```bash
# Python 3.10+
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r backend/requirements.txt

# Run dev server (hot-reload)
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

Visit `http://localhost:8000`.

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/scan` | Start a new scan job |
| `GET`  | `/api/jobs/{id}` | Poll job status & results |
| `GET`  | `/api/jobs/{id}/export/csv` | Download results as CSV |
| `GET`  | `/api/jobs/{id}/export/json` | Download results as JSON |
| `GET`  | `/api/health` | Health check |

### POST /api/scan

```json
{
  "usernames": ["alice", "bob"],
  "timeout": 30
}
```

Response:

```json
{ "job_id": "uuid-here" }
```

### GET /api/jobs/{id}

```json
{
  "id": "...",
  "status": "done",           // queued | running | done | failed
  "usernames": ["alice"],
  "current_username": null,
  "results": {
    "alice": [
      { "platform": "GitHub", "status": "found", "url": "https://github.com/alice" },
      { "platform": "Twitter", "status": "not_found", "url": "" }
    ]
  },
  "error": null
}
```

---

## Cloud Deployment

### Render (free tier)

1. Push this repo to GitHub.
2. Go to [render.com](https://render.com) → **New Web Service**.
3. Connect your repo.
4. Settings:
   - **Environment**: Docker
   - **Port**: `8000`
5. Click **Deploy**.

Render detects the `Dockerfile` automatically.

---

### Railway

```bash
# Install Railway CLI
npm install -g @railway/cli

railway login
railway init
railway up
```

Or connect via the Railway dashboard → **New Project → Deploy from GitHub Repo**.

---

### VPS (DigitalOcean / Hetzner / Linode)

```bash
# On your server (Ubuntu 22.04+)
apt update && apt install -y docker.io docker-compose-plugin git

git clone https://github.com/YOUR_ORG/sherlock-web.git
cd sherlock-web

docker compose up -d --build

# Firewall: allow port 8000 (or put Nginx in front)
ufw allow 8000
```

**Nginx reverse proxy (optional, port 80/443):**

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

Add TLS with Certbot: `certbot --nginx -d your-domain.com`

---

### Fly.io

```bash
fly launch         # auto-detects Dockerfile
fly deploy
```

---

## Security Notes

- Input validation strips shell metacharacters before passing to subprocess.
- Sherlock is run as a Python module (`python -m sherlock`), not via shell=True.
- Rate limiting: 5 scans per IP per minute (in-memory; use Redis for multi-instance).
- Results are stored in-memory and are cleared on restart — no persistence.
- No authentication is bundled; add HTTP Basic Auth or OAuth at the reverse proxy level for production.

---

## License

MIT — see `LICENSE`.
Sherlock itself is MIT licensed: https://github.com/sherlock-project/sherlock

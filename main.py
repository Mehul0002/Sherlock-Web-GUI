import asyncio
import csv
import io
import json
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, validator

# ── App setup ──────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Sherlock Web GUI",
    description="Public OSINT username search across 400+ social networks",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── In-memory job store ────────────────────────────────────────────────────────
jobs: Dict[str, dict] = {}

# ── Simple in-memory rate limiter ─────────────────────────────────────────────
rate_store: Dict[str, List[float]] = defaultdict(list)
RATE_LIMIT = 5          # max requests
RATE_WINDOW = 60        # per 60 seconds

def check_rate_limit(ip: str) -> bool:
    now = time.time()
    hits = [t for t in rate_store[ip] if now - t < RATE_WINDOW]
    rate_store[ip] = hits
    if len(hits) >= RATE_LIMIT:
        return False
    rate_store[ip].append(now)
    return True

# ── Request models ─────────────────────────────────────────────────────────────
FORBIDDEN_CHARS = set(';&|`$(){}[]<>\\"\'\n\r\t')

class ScanRequest(BaseModel):
    usernames: List[str]
    timeout: int = 30

    @validator("usernames")
    def validate_usernames(cls, v):
        if not v:
            raise ValueError("At least one username is required")
        if len(v) > 10:
            raise ValueError("Maximum 10 usernames per scan")
        cleaned = []
        for u in v:
            u = u.strip()
            if not u:
                continue
            if len(u) > 60:
                raise ValueError(f"Username too long: {u}")
            bad = set(u) & FORBIDDEN_CHARS
            if bad:
                raise ValueError(f"Invalid characters in username: {bad}")
            cleaned.append(u)
        if not cleaned:
            raise ValueError("No valid usernames provided")
        return cleaned

    @validator("timeout")
    def validate_timeout(cls, v):
        return max(10, min(v, 120))

# ── Parse sherlock output ─────────────────────────────────────────────────────
def parse_sherlock_output(stdout: str, stderr: str) -> List[dict]:
    results = []
    seen = set()

    for line in stdout.splitlines():
        line = line.strip()
        # Remove ANSI escape codes
        import re
        line = re.sub(r'\x1b\[[0-9;]*m', '', line)

        if line.startswith("[+]"):
            # Found
            rest = line[3:].strip()
            if ":" in rest:
                platform, url = rest.split(":", 1)
                platform = platform.strip()
                url = url.strip()
                if platform not in seen:
                    seen.add(platform)
                    results.append({
                        "platform": platform,
                        "status": "found",
                        "url": url,
                    })
        elif line.startswith("[-]"):
            rest = line[3:].strip()
            if ":" in rest:
                platform = rest.split(":")[0].strip()
                if platform not in seen:
                    seen.add(platform)
                    results.append({
                        "platform": platform,
                        "status": "not_found",
                        "url": "",
                    })
        elif line.startswith("[!]"):
            # Errors / unavailable
            rest = line[3:].strip()
            if ":" in rest:
                platform = rest.split(":")[0].strip()
                if platform and platform not in seen:
                    seen.add(platform)
                    results.append({
                        "platform": platform,
                        "status": "error",
                        "url": "",
                    })

    return results

# ── Run sherlock ───────────────────────────────────────────────────────────────
async def run_sherlock(job_id: str, usernames: List[str], timeout: int):
    jobs[job_id]["status"] = "running"
    all_results = {}

    for username in usernames:
        jobs[job_id]["current_username"] = username
        all_results[username] = []

        cmd = [
            sys.executable, "-m", "sherlock",
            username,
            "--no-color",
            "--print-all",
            "--timeout", str(timeout),
            "--output", "/dev/null",   # suppress file output
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=timeout + 30,
                )
            except asyncio.TimeoutError:
                proc.kill()
                jobs[job_id]["error"] = f"Timeout scanning {username}"
                continue

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            all_results[username] = parse_sherlock_output(stdout, stderr)

        except FileNotFoundError:
            jobs[job_id]["error"] = (
                "Sherlock is not installed. Run: pip install sherlock-project"
            )
            jobs[job_id]["status"] = "failed"
            return
        except Exception as e:
            jobs[job_id]["error"] = str(e)
            jobs[job_id]["status"] = "failed"
            return

    jobs[job_id]["results"] = all_results
    jobs[job_id]["status"] = "done"

# ── Endpoints ──────────────────────────────────────────────────────────────────
@app.post("/api/scan")
async def start_scan(request: Request, body: ScanRequest):
    ip = request.client.host
    if not check_rate_limit(ip):
        raise HTTPException(429, "Rate limit exceeded. Max 5 scans per minute.")

    job_id = str(uuid.uuid4())
    jobs[job_id] = {
        "id": job_id,
        "status": "queued",
        "usernames": body.usernames,
        "results": {},
        "current_username": None,
        "error": None,
        "created_at": time.time(),
    }

    asyncio.create_task(run_sherlock(job_id, body.usernames, body.timeout))
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/jobs/{job_id}/export/csv")
async def export_csv(job_id: str):
    job = jobs.get(job_id)
    if not job or job["status"] != "done":
        raise HTTPException(404, "Job not ready")

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Username", "Platform", "Status", "URL"])

    for username, results in job["results"].items():
        for r in results:
            writer.writerow([username, r["platform"], r["status"], r["url"]])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="sherlock_{job_id[:8]}.csv"'},
    )


@app.get("/api/jobs/{job_id}/export/json")
async def export_json(job_id: str):
    job = jobs.get(job_id)
    if not job or job["status"] != "done":
        raise HTTPException(404, "Job not ready")

    payload = json.dumps(job["results"], indent=2)
    return StreamingResponse(
        iter([payload]),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="sherlock_{job_id[:8]}.json"'},
    )


@app.get("/api/health")
async def health():
    return {"status": "ok"}


# ── Serve frontend ─────────────────────────────────────────────────────────────
frontend_path = Path(__file__).parent.parent / "frontend" / "static"
if frontend_path.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_path)), name="static")

    @app.get("/")
    async def serve_index():
        return FileResponse(str(frontend_path / "index.html"))

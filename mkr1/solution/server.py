"""Backend server for LogSentinel AI (MKR 1).

Run:
    python server.py
    python server.py --port 8090
"""

import argparse
from collections import OrderedDict
from datetime import datetime, timezone
import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import webbrowser

PORT = 8090
SOLUTION_DIR = os.path.dirname(os.path.abspath(__file__))
MKR_ROOT = os.path.dirname(SOLUTION_DIR)
EVIDENCE_DIR = os.path.join(MKR_ROOT, "evidence")
SAMPLE_LOGS_DIR = os.path.join(SOLUTION_DIR, "sample_logs")
ENV_PATH = os.path.join(SOLUTION_DIR, ".env")
ENV_EXAMPLE_PATH = os.path.join(SOLUTION_DIR, ".env.example")


def load_env_file():
    config = {
        "OLLAMA_BASE_URL": "http://localhost:11434/v1",
        "OLLAMA_MODEL": "qwen3:1.7b",
        "SSH_HOST": "",
        "SSH_PORT": "22",
        "SSH_USER": "",
        "SSH_KEY_PATH": "",
        "LOG_SOURCES": "journalctl,postgresql,adguard,nginx",
    }
    target = ENV_PATH if os.path.exists(ENV_PATH) else ENV_EXAMPLE_PATH
    if os.path.exists(target):
        with open(target, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k in config:
                    config[k] = v
    if not os.path.exists(ENV_PATH) and config["SSH_HOST"] == "192.168.1.100":
        config["SSH_HOST"] = ""
    return config


def normalize_signature(line: str) -> str:
    """Зводить схожі рядки логів до спільної сигнатури для групування повторів."""
    sig = re.sub(r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\s*[A-Z]{2,4})?", "<TS>", line)
    sig = re.sub(r"[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}", "<TS>", sig)
    sig = re.sub(r"\[\d+\]", "[<PID>]", sig)
    sig = re.sub(r"\*\d+", "*<ID>", sig)
    sig = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b", "<IP>", sig)
    sig = re.sub(r"\b\d+\b", "<N>", sig)
    return sig.strip()


def deduplicate_logs(raw_text: str, max_entries: int = 60):
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    raw_count = len(lines)
    if raw_count == 0:
        return {
            "cleaned_text": "",
            "raw_lines": 0,
            "unique_lines": 0,
            "reduction_pct": 0.0,
        }

    buckets = OrderedDict()
    for ln in lines:
        sig = normalize_signature(ln)
        if sig not in buckets:
            buckets[sig] = {"example": ln, "count": 1}
        else:
            buckets[sig]["count"] += 1

    formatted = []
    for item in list(buckets.values())[:max_entries]:
        if item["count"] > 1:
            formatted.append(f"{item['example']}  [повторено {item['count']}x]")
        else:
            formatted.append(item["example"])

    unique_count = len(formatted)
    reduction = round((1 - unique_count / raw_count) * 100, 1) if raw_count > 0 else 0.0

    return {
        "cleaned_text": "\n".join(formatted),
        "raw_lines": raw_count,
        "unique_lines": unique_count,
        "reduction_pct": max(0.0, reduction),
    }


def run_ssh_command(host: str, port: str, user: str, key_path: str, remote_cmd: str, timeout: int = 20):
    cmd = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=6",
        "-o", "StrictHostKeyChecking=accept-new",
        "-p", str(port or "22"),
    ]
    if key_path:
        expanded = os.path.expanduser(key_path)
        if os.path.exists(expanded):
            cmd.extend(["-i", expanded])
    target = f"{user}@{host}" if user else host
    cmd.extend([target, remote_cmd])

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0 and not proc.stdout.strip():
        err = proc.stderr.strip() or f"SSH exit code {proc.returncode}"
        raise RuntimeError(err)
    return proc.stdout


def build_remote_log_script(sources: list[str], lines_per_source: int = 40) -> str:
    parts = []
    n = max(10, min(int(lines_per_source), 150))

    if "journalctl" in sources:
        parts.append(
            f"echo '--> [JOURNALCTL ERRORS] <--'; "
            f"journalctl --since '7 days ago' -p err..emerg -n {n} --no-pager 2>/dev/null || true"
        )
    if "postgresql" in sources:
        parts.append(
            f"echo '--> [POSTGRESQL] <--'; "
            f"(journalctl --since '7 days ago' -u 'postgresql*' -n {n} --no-pager 2>/dev/null || "
            f"tail -n {n} /var/log/postgresql/postgresql-*-main.log 2>/dev/null || true)"
        )
    if "adguard" in sources:
        parts.append(
            f"echo '--> [ADGUARD HOME] <--'; "
            f"(journalctl --since '7 days ago' -u AdGuardHome -n {n} --no-pager 2>/dev/null || "
            f"tail -n {n} /opt/AdGuardHome/data/AdGuardHome.log 2>/dev/null || true)"
        )
    if "nginx" in sources:
        parts.append(
            f"echo '--> [NGINX ERROR LOG] <--'; "
            f"(tail -n {n} /var/log/nginx/error.log 2>/dev/null || "
            f"journalctl --since '7 days ago' -u nginx -n {n} --no-pager 2>/dev/null || true)"
        )
    return " ; ".join(parts) if parts else f"journalctl --since '7 days ago' -p err..emerg -n {n} --no-pager"


class LogSentinelHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=SOLUTION_DIR, **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200, "ok")
        self.end_headers()

    def send_json(self, data: dict, status: int = 200):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="ignore")
        return json.loads(raw) if raw else {}

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/config":
            cfg = load_env_file()
            samples = []
            if os.path.isdir(SAMPLE_LOGS_DIR):
                samples = sorted(f for f in os.listdir(SAMPLE_LOGS_DIR) if f.endswith((".log", ".txt")))
            self.send_json({
                "ollama_base_url": cfg["OLLAMA_BASE_URL"],
                "ollama_model": cfg["OLLAMA_MODEL"],
                "ssh_configured": bool(cfg["SSH_HOST"]),
                "ssh_host": cfg["SSH_HOST"],
                "ssh_user": cfg["SSH_USER"],
                "log_sources": [s.strip() for s in cfg["LOG_SOURCES"].split(",") if s.strip()],
                "sample_files": samples,
            })
            return
        super().do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0]

        if path == "/api/collect":
            try:
                body = self.read_json_body()
                mode = body.get("mode", "ssh")
                sources = body.get("sources") or ["journalctl", "postgresql", "adguard", "nginx"]
                lines_limit = int(body.get("lines", 45))
                cfg = load_env_file()

                raw_logs = ""
                source_label = ""

                if mode == "ssh":
                    host = (body.get("ssh_host") or cfg["SSH_HOST"]).strip()
                    user = (body.get("ssh_user") or cfg["SSH_USER"]).strip()
                    port = (body.get("ssh_port") or cfg["SSH_PORT"]).strip()
                    key = cfg["SSH_KEY_PATH"]
                    if not host:
                        self.send_json({"error": "SSH_HOST не вказано в .env. Оберіть тестовий файл або ручний ввід."}, 400)
                        return
                    remote_cmd = build_remote_log_script(sources, lines_limit)
                    raw_logs = run_ssh_command(host, port, user, key, remote_cmd)
                    source_label = f"SSH ({user}@{host})"

                elif mode == "sample":
                    filename = os.path.basename(body.get("sample_file", ""))
                    full_path = os.path.join(SAMPLE_LOGS_DIR, filename)
                    if not filename or not os.path.exists(full_path):
                        self.send_json({"error": "Тестовий файл логів не знайдено."}, 404)
                        return
                    with open(full_path, "r", encoding="utf-8", errors="ignore") as f:
                        raw_logs = f.read()
                    source_label = f"Sample ({filename})"

                else:
                    self.send_json({"error": f"Невідомий режим збору: {mode}"}, 400)
                    return

                dedup = deduplicate_logs(raw_logs)
                self.send_json({
                    "source": source_label,
                    "raw_logs": raw_logs,
                    **dedup,
                })
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        if path == "/api/log-run":
            try:
                body = self.read_json_body()
                os.makedirs(EVIDENCE_DIR, exist_ok=True)
                record = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    **body,
                }
                log_file = os.path.join(EVIDENCE_DIR, "runs.jsonl")
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                self.send_json({"saved": True, "file": "evidence/runs.jsonl"})
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        self.send_json({"error": "Not found"}, 404)


def run():
    parser = argparse.ArgumentParser(description="Run LogSentinel AI web server")
    parser.add_argument("--port", type=int, default=PORT, help=f"Port to run on (default {PORT})")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    try:
        with socketserver.TCPServer(("", args.port), LogSentinelHandler) as httpd:
            url = f"http://localhost:{args.port}"
            print(f"LogSentinel AI URL: {url}")
            print(f"Evidence directory: {EVIDENCE_DIR}")
            if not args.no_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            httpd.serve_forever()
    except OSError as e:
        print(f"Error starting server on port {args.port}: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nServer stopped.")
        sys.exit(0)


if __name__ == "__main__":
    run()
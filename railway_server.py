#!/usr/bin/env python3
"""HTTP nhỏ: Chrome headless login → SPC_ST, tắt ngay.

Local:  PORT=8080 python railway_server.py
Deploy: Dockerfile.railway + Railway hoặc Render (render.yaml)

POST /batch-login
  {"listUser":[{"username":"...","password":"...","SPC_F":"..."}]}
GET  /health
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from test_refresh_cookie import parse_refresh_line, run_login_test

# ponytail: 1 Chrome tại một thời điểm — RAM Railway Free/Hobby thấp
_lock = threading.Lock()


def _one_login(item: dict) -> dict:
    username = str(item.get("username") or item.get("user") or "").strip()
    password = str(item.get("password") or item.get("pass") or "").strip()
    spc_f = str(item.get("SPC_F") or item.get("spc_f") or "").strip()
    line = str(item.get("line") or "").strip()
    if line:
        try:
            username, password, spc_f = parse_refresh_line(line)
        except ValueError as e:
            return {"username": username, "error": 1, "des": str(e), "spcSt": ""}
    if spc_f.lower().startswith("spc_f="):
        spc_f = spc_f.split("=", 1)[1].strip()
    if not username or not password or not spc_f:
        return {"username": username, "error": 1, "des": "thiếu username/password/SPC_F", "spcSt": ""}
    try:
        out = run_login_test(username, password, spc_f, save_files=False)
    except Exception as e:
        return {"username": username, "error": 1, "des": str(e), "spcSt": ""}
    if out.get("ok") and out.get("spc_st"):
        return {
            "username": username,
            "error": 0,
            "des": "lấy SPC_ST thành công",
            "spcSt": out["spc_st"],
            "userid": out.get("userid"),
        }
    return {
        "username": username,
        "error": 1,
        "des": out.get("error") or "login fail",
        "spcSt": "",
    }


def handle_batch(body: dict) -> dict:
    users = body.get("listUser") or body.get("users") or []
    if not users and body.get("username"):
        users = [body]
    if not isinstance(users, list) or not users:
        raise ValueError("cần listUser")
    results = []
    with _lock:
        for item in users:
            if not isinstance(item, dict):
                results.append({"error": 1, "des": "item không phải object", "spcSt": ""})
                continue
            results.append(_one_login(item))
    return {"results": results}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys_stderr = __import__("sys").stderr
        sys_stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, code: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self._send(200, {"ok": True})

    def do_HEAD(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/health"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/health"):
            self._send(200, {"ok": True, "service": "cookie-refresh"})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path not in ("/batch-login", "/refresh"):
            self._send(404, {"error": "not found"})
            return
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("JSON phải là object")
            self._send(200, handle_batch(body))
        except Exception as e:
            self._send(400, {"error": str(e)})


def main() -> None:
    port = int(os.environ.get("PORT") or "8080")
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"cookie-refresh listening :{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()

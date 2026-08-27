#!/usr/bin/env python3
"""
Làm mới cookie Shopee: username|password|SPC_F=...

Chrome chạy ngầm (headless, không UI), chặn ảnh/font/media,
có SPC_ST thì tắt ngay.

  python test_refresh_cookie.py "user|pass|SPC_F=..."
  python test_refresh_cookie.py --selfcheck

Không ghi mật khẩu ra file kết quả.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "results"
LOGIN_URL = "https://shopee.vn/buyer/login"
BLOCK_RESOURCE_TYPES = frozenset({"image", "media", "font", "imageset"})
BLOCK_URL_BITS = (
    "google-analytics",
    "googletagmanager",
    "doubleclick",
    "facebook.com/tr",
    "hotjar",
    "clarity.ms",
)
CHROME_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-dev-shm-usage",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--disable-translate",
    "--metrics-recording-only",
    "--mute-audio",
    "--no-first-run",
    "--headless=new",
    "--blink-settings=imagesEnabled=false",
]


def parse_refresh_line(raw: str) -> tuple[str, str, str]:
    """user|pass|SPC_F=...  →  (username, password, spc_f_value)."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("dòng trống")
    # Cho phép dán nhiều dòng; lấy dòng có đủ 2 dấu |
    line = text
    for candidate in text.splitlines():
        if candidate.count("|") >= 2:
            line = candidate.strip()
            break
    parts = line.split("|", 2)
    if len(parts) != 3:
        raise ValueError("cần đúng dạng: username|password|SPC_F=...")
    user, password, spc = (p.strip() for p in parts)
    if not user or not password:
        raise ValueError("thiếu username hoặc password")
    m = re.match(r"(?i)^SPC_F\s*=\s*(.+)$", spc)
    if not m:
        raise ValueError("phần 3 phải là SPC_F=...")
    spc_f = m.group(1).strip()
    if not spc_f:
        raise ValueError("SPC_F rỗng")
    return user, password, spc_f


def _selfcheck_parser() -> None:
    u, p, f = parse_refresh_line(
        "acc_demo|Pass@123|SPC_F=210475319446738_8f1b8cfbc3afebcd_R9C82716396"
    )
    assert u == "acc_demo" and p == "Pass@123"
    assert f.startswith("210475319446738_")
    try:
        parse_refresh_line("only|two")
        raise AssertionError("must fail")
    except ValueError:
        pass
    print("[selfcheck] parse_refresh_line OK")


def _cookies_to_text(jar: dict[str, str]) -> str:
    prefer = [
        "SPC_ST",
        "SPC_U",
        "SPC_F",
        "SPC_SI",
        "SPC_T_ID",
        "SPC_T_IV",
        "SPC_R_T_ID",
        "SPC_R_T_IV",
        "SPC_CLIENTID",
        "csrftoken",
        "language",
        "userid",
        "SPC_SEC_SI",
        "SPC_DH",
        "SPC_DID",
        "SPC_B_SI",
        "SPC_AFTID",
        "SPC_RNBV",
        "SPC_P_V",
        "shopee_token",
    ]
    lines: list[str] = []
    seen: set[str] = set()
    for k in prefer:
        if k in jar and jar[k]:
            lines.append(f"{k}={jar[k]}")
            seen.add(k.lower())
    for k, v in sorted(jar.items()):
        if k.lower() in seen or not v:
            continue
        if k.lower() in ("password", "pass", "pwd"):
            continue
        lines.append(f"{k}={v}")
    return "\n".join(lines)


def _block_heavy(route) -> None:
    req = route.request
    if req.resource_type in BLOCK_RESOURCE_TYPES:
        route.abort()
        return
    url = req.url.lower()
    if any(bit in url for bit in BLOCK_URL_BITS):
        route.abort()
        return
    route.continue_()


def _jar(context) -> dict[str, str]:
    return {c["name"]: c["value"] for c in context.cookies() if c.get("name")}


def _has_session(jar: dict[str, str]) -> bool:
    return bool(jar.get("SPC_ST") and (jar.get("SPC_U") or jar.get("userid")))


def run_login_test(username: str, password: str, spc_f: str, *, save_files: bool = True) -> dict:
    from playwright.sync_api import sync_playwright

    if save_files:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
    result: dict = {
        "ok": False,
        "username": username,
        "spc_f_in": spc_f,
        "error": None,
        "has_spc_st": False,
        "cookie_file": None,
    }

    with sync_playwright() as p:
        # Không cửa sổ — headless luôn
        browser = p.chromium.launch(headless=True, args=CHROME_ARGS)
        context = browser.new_context(
            viewport={"width": 900, "height": 700},
            locale="vi-VN",
            java_script_enabled=True,
        )
        context.route("**/*", _block_heavy)
        page = context.new_page()

        for domain in (".shopee.vn", "shopee.vn"):
            context.add_cookies(
                [
                    {"name": "SPC_F", "value": spc_f, "domain": domain, "path": "/"},
                    {"name": "language", "value": "vi", "domain": domain, "path": "/"},
                ]
            )

        print("→ Login (chặn ảnh/font/media, chờ form chậm)...")
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=120_000)

        try:
            user_sel = (
                'input[name="loginKey"], input[type="text"], '
                'input[autocomplete="username"]'
            )
            pass_sel = 'input[name="password"], input[type="password"]'
            page.locator(user_sel).first.wait_for(state="visible", timeout=45_000)
            page.locator(user_sel).first.fill(username, timeout=45_000)
            page.locator(pass_sel).first.fill(password, timeout=45_000)
            for label in ("Đăng nhập", "Log in", "Login"):
                btn = page.get_by_role("button", name=re.compile(label, re.I))
                if btn.count():
                    btn.first.click(timeout=15_000)
                    break
            print("→ Đã submit form (ngầm), chờ SPC_ST rồi tắt Chrome...")
        except Exception as e:
            result["error"] = f"auto-fill fail: {e}"
            print("✗", result["error"])
            browser.close()
            return result

        deadline = time.time() + 180
        while time.time() < deadline:
            jar = _jar(context)
            if _has_session(jar):
                break
            url = page.url or ""
            if "/buyer/login" not in url and jar.get("SPC_ST"):
                break
            time.sleep(0.4)
        else:
            jar = _jar(context)

        result["has_spc_st"] = bool(jar.get("SPC_ST"))
        result["cookie_keys"] = sorted(jar.keys())

        if not jar.get("SPC_ST"):
            result["error"] = "timeout / chưa có SPC_ST"
            print("✗ Thất bại:", result["error"])
            browser.close()
            return result

        meta = {
            "ok": True,
            "username": username,
            "spc_f_in": spc_f,
            "spc_f_out": jar.get("SPC_F"),
            "has_spc_st": True,
            "userid": jar.get("userid") or jar.get("SPC_U"),
            "spc_st": jar.get("SPC_ST"),
            "cookie_text": _cookies_to_text(jar),
            "cookie_keys": sorted(jar.keys()),
        }
        if save_files:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            cookie_path = OUT_DIR / f"refresh_test_{stamp}_{username}.txt"
            meta_path = OUT_DIR / f"refresh_test_{stamp}_{username}.json"
            cookie_path.write_text(meta["cookie_text"], encoding="utf-8")
            disk = {k: v for k, v in meta.items() if k not in ("spc_st", "cookie_text")}
            disk["cookie_file"] = str(cookie_path)
            meta_path.write_text(json.dumps(disk, ensure_ascii=False, indent=2), encoding="utf-8")
            meta["cookie_file"] = str(cookie_path)
            print(f"  cookie → {cookie_path}")
        result.update(meta)
        result["ok"] = True
        print("✓ Có SPC_ST — tắt Chrome ngay")
        browser.close()
        return result


def main() -> int:
    if "--selfcheck" in sys.argv:
        _selfcheck_parser()
        return 0

    raw = ""
    args = [a for a in sys.argv[1:] if a != "--selfcheck"]
    if args:
        raw = args[0]
    else:
        print("Dán 1 dòng dạng: username|password|SPC_F=...")
        print("(Ctrl+Z rồi Enter trên Windows nếu dán xong)")
        raw = sys.stdin.read().strip() or input("line> ").strip()

    try:
        user, password, spc_f = parse_refresh_line(raw)
    except ValueError as e:
        print("Parse lỗi:", e)
        return 2

    print(f"User : {user}")
    print(f"SPC_F: {spc_f[:20]}... ({len(spc_f)} chars)")
    print("Mode : headless (không UI, tắt ngay khi có cookie)")
    print("Password: (ẩn)")

    try:
        out = run_login_test(user, password, spc_f)
    except ImportError:
        print("Thiếu playwright. Cài:")
        print("  pip install playwright")
        print("  playwright install chromium")
        return 3
    except Exception as e:
        print("Lỗi runtime:", e)
        return 1

    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())

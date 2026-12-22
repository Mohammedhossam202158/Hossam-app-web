"""نقطة تشغيل نسخة الويب المحلية (Localhost Only — 127.0.0.1 بدون إنترنت).

الاستخدام:
    python run_web.py
    python run_web.py --port 8000 --no-browser
"""
from __future__ import annotations

import argparse
import os
import socket
import threading
import time
import webbrowser

import uvicorn

HOST = "127.0.0.1"  # محلي فقط — لا يقبل أي اتصال من خارج الجهاز


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def _pick_port(preferred: int) -> int:
    for p in range(preferred, preferred + 20):
        if _is_port_free(p):
            return p
    return preferred


def main() -> None:
    parser = argparse.ArgumentParser(description="تشغيل نظام المكاتبات محلياً على 127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("CORRESPONDENCE_PORT", "8000")))
    parser.add_argument("--no-browser", action="store_true", help="عدم فتح المتصفح تلقائياً")
    args = parser.parse_args()

    port = _pick_port(args.port)
    url = f"http://{HOST}:{port}"
    print("=" * 60)
    print(f"  نظام إدارة المكاتبات والإشارات — نسخة الويب المحلية")
    print(f"  العنوان: {url}")
    print(f"  الوضع: محلي فقط (127.0.0.1) — بدون إنترنت")
    print("  للإغلاق اضغط Ctrl+C")
    print("=" * 60)

    if not args.no_browser:
        def _open():
            time.sleep(1.1)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run("web.server:app", host=HOST, port=port, log_level="info")


if __name__ == "__main__":
    main()

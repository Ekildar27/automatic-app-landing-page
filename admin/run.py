#!/usr/bin/env python3
"""启动本机管理面板：http://127.0.0.1:5055"""
from __future__ import annotations

import sys
from pathlib import Path

# 保证可导入同目录模块
ADMIN_DIR = Path(__file__).resolve().parent
if str(ADMIN_DIR) not in sys.path:
    sys.path.insert(0, str(ADMIN_DIR))

from app import app  # noqa: E402


def main() -> None:
    print("Ekildar 本地管理 → http://127.0.0.1:5055")
    print("仅本机访问。Ctrl+C 退出。")
    app.run(host="127.0.0.1", port=5055, debug=False)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""一次运行全部 4 个爬虫；单个失败不影响其他任务。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SCRIPTS = ["vps_deals.py", "github_trending.py", "ai_news.py", "video_trending.py"]


def main() -> int:
    results = {}
    for script in SCRIPTS:
        print(f"\n===== 运行 {script} =====", flush=True)
        proc = subprocess.run([sys.executable, str(BASE_DIR / script)], cwd=BASE_DIR)
        results[script] = proc.returncode

    print("\n===== 汇总 =====")
    for script, code in results.items():
        print(f"{script}: {'成功' if code == 0 else f'失败（退出码 {code}）'}")
    return 0 if all(code == 0 for code in results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

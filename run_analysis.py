#!/usr/bin/env python3
"""项目入口：生成可复核的 JSON 与 Markdown 报告。

隔离模式运行（不读取 PYTHONPATH 等环境变量与当前目录注入）：
    python3 -I run_analysis.py
    python3 -I run_analysis.py --json-only
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from analysis.cli import main  # noqa: E402

if __name__ == "__main__":
    main()

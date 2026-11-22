"""命令行入口：生成可复核的 JSON 与 Markdown 报告。"""
from __future__ import annotations

import json
from argparse import ArgumentParser

from . import report


def main() -> None:
    parser = ArgumentParser(description="家庭照护负担调查的可比估计与再访设计")
    parser.add_argument("--json-only", action="store_true", help="只输出 JSON 到标准输出")
    options = parser.parse_args()
    if options.json_only:
        print(json.dumps(report.run(), ensure_ascii=False, indent=2))
        return
    json_path, md_path = report.write_reports()
    print(f"已写出 {json_path}")
    print(f"已写出 {md_path}")


if __name__ == "__main__":
    main()

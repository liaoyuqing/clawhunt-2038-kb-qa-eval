"""eval-pii-scan：用例、夹具与说明文档的个人信息与密钥扫描（AC1）。

用法：
    python tools/eval_pii_scan.py --root . [--kb kb]
退出码：0 无命中；1 有命中。
扫描对象：仓库内全部文本文件（跳过 .git 与 __pycache__）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import kb  # noqa: E402

TEXT_SUFFIXES = {".md", ".jsonl", ".json", ".yaml", ".yml", ".py", ".txt", ".log", ".ps1", ".sh", ".cfg", ".ini"}
SKIP_DIRS = {".git", "__pycache__", ".mypy_cache", ".pytest_cache"}

PATTERNS = (
    ("cn_mobile", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "疑似手机号"),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "疑似邮箱"),
    ("cn_id_card", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "疑似身份证号"),
    ("bank_card", re.compile(r"(?<!\d)(?:4\d{15}|5[1-5]\d{14}|62\d{14,17})(?!\d)"), "疑似银行卡号"),
    ("ipv4", re.compile(r"(?<![\d.])(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?![\d.])"), "疑似 IP 地址"),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "疑似 GitHub 令牌"),
    ("api_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}"), "疑似接口密钥"),
    ("password_assignment", re.compile(r"(?i)(password|passwd|pwd|口令|密码)\s*[:=]\s*\S+"), "疑似口令赋值"),
)


def iter_text_files(root: Path):
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        yield path


def scan_file(path: Path) -> list[dict]:
    findings: list[dict] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        for name, pattern, label in PATTERNS:
            for match in pattern.finditer(line):
                findings.append(
                    {"file": str(path), "line": lineno, "rule": name, "label": label, "sample": match.group(0)}
                )
    return findings


def scan(root: Path) -> list[dict]:
    findings: list[dict] = []
    for path in iter_text_files(root):
        findings.extend(scan_file(path))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="eval-pii-scan：个人信息与密钥扫描")
    parser.add_argument("--root", default=".")
    parser.add_argument("--kb", default="kb")
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)

    findings = scan(Path(args.root).resolve())
    docs = kb.load_docs(Path(args.kb))
    not_fictional = [doc.get("doc_id") for doc in docs if doc.get("fictional") is not True]

    for item in findings:
        rel = Path(item["file"]).name
        print(f"HIT|{rel}:{item['line']}|{item['rule']}|{item['label']}")
    print(f"SCAN|文件后缀 {len(TEXT_SUFFIXES)} 类|命中 {len(findings)}|知识库文档未标记虚构 {len(not_fictional)}")
    failed = bool(findings) or bool(not_fictional)
    if args.json:
        Path(args.json).write_text(
            json.dumps({"findings": findings, "not_fictional": not_fictional, "passed": not failed}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    print("RESULT|" + ("PASS" if not failed else "FAIL"))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

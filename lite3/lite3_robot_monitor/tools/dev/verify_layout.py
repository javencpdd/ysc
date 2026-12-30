#!/usr/bin/env python3
"""Verify the physical migration, local documentation links and release boundaries."""

import argparse
import csv
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
MATRIX = "docs/plan/migration.csv"
SERVICES = {"capture", "control", "gateway", "publishd", "state", "video"}
DOCS = ("docs/plan", "docs/history/v1", "docs/operations", "deploy/policies")


def targets(path):
    group = re.search(r"\{([^{}]+)\}", path)
    if group:
        for part in group[1].split(","):
            yield from targets(path[: group.start()] + part + path[group.end() :])
    elif path.startswith("services/*/"):
        for service in sorted(SERVICES):
            yield path.replace("*", service)
    else:
        if any(pattern in path for pattern in ("*", "{", "}", "?", "[", "]")):
            raise ValueError("未知的路径表达式 " + path)
        yield path


def inside(root, value):
    path = Path(value)
    if not value or path.is_absolute() or ".." in path.parts or "." == str(path):
        raise ValueError("迁移表包含越界路径 " + value)
    full = root / path
    full.resolve().relative_to(root)
    return full


def validate(root, retired=False):
    problems = []
    previous = set()
    expected = set()
    with (root / MATRIX).open(encoding="utf-8-sig", newline="") as matrix:
        rows = csv.reader(matrix)
        next(rows)
        for line, row in enumerate(rows, 2):
            if len(row) != 5 or not all(field.strip() for field in row):
                problems.append(f"迁移表第 {line} 行不完整")
                continue
            old, stage, action, destination, _ = row
            if old in previous or not re.fullmatch(r"M[0-6]", stage):
                problems.append(f"迁移表第 {line} 行阶段或路径重复 {old}")
            previous.add(old)
            path = inside(root, old)
            for column in destination.split(" | "):
                for rel in targets(column):
                    dest = inside(root, rel)
                    expected.add(rel)
                    if rel.endswith("/"):
                        if not dest.is_dir() or not any(dest.iterdir()):
                            problems.append("缺失或空目录 " + rel)
                    elif not dest.is_file() or not dest.stat().st_size:
                        problems.append("缺失或空文件 " + rel)
            if retired and old != destination and (path.exists() or path.is_symlink()):
                problems.append("仍保留 V1 入口 " + old)
    if len(previous) != 79:
        problems.append("迁移表与 V1 基线的 79 个路径不符")
    if retired:
        for directory in ("backend", "frontend", "note"):
            if (root / directory).exists():
                problems.append("仍保留 V1 目录 " + directory)
    return problems, len(previous), len(expected)


def links(root):
    errors = []
    pages = [root / "README.md", root / "tests/README.md"]
    for subdir in DOCS:
        pages.extend((root / subdir).glob("*.md"))
    for page in pages:
        for link in re.findall(r"\]\(([^)\n]+)\)", page.read_text(encoding="utf-8")):
            url = urlsplit(link)
            if url.scheme or not url.path:
                continue
            target = (page.parent / unquote(url.path)).resolve()
            boundary = root / "docs/operations" if page.parent == root / "docs/operations" else root
            if boundary not in target.parents or not target.exists():
                errors.append(f"{page.relative_to(root)} 含断链或越界链接 {link}")
    return errors, len(pages)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--retired", action="store_true", help="检查停用入口是否清理完成")
    args = parser.parse_args()
    errors, old, new = validate(ROOT, args.retired)
    broken, pages = links(ROOT)
    errors.extend(broken)
    for error in errors:
        print(error, file=sys.stderr)
    print(f"迁移核对 {old} 项，落点 {new} 处，文档 {pages} 份，异常 {len(errors)} 项")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

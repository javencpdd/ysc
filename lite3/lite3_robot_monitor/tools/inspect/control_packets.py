"""Summarize a previously exported /control/audit JSON file. No socket or replay entry point."""

import argparse
import json
from pathlib import Path


def summarize(records):
    if not isinstance(records, list):
        raise ValueError("需要审计记录数组")
    for row in records:
        packets = row.get("packets", [])
        if not isinstance(packets, list) or not all(isinstance(p, str) for p in packets):
            raise ValueError("审计中的报文列表无效")
        lengths = [len(bytes.fromhex(item)) for item in packets]
        yield {
            "id": row["id"],
            "action": row["action"],
            "result": row["result"],
            "name": row.get("name"),
            "packets": len(lengths),
            "bytes": sum(lengths),
            "distinct": len(set(packets)),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("audit", type=Path)
    args = parser.parse_args()
    for summary in summarize(json.loads(args.audit.read_text())):
        print(json.dumps(summary, ensure_ascii=False))

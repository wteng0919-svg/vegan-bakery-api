"""独立可执行的维护任务（不在 API 进程启动时自动运行）。

用法：
  python -m app.worker expire-orders [--limit 200]

任务幂等：重复执行只会处理仍处于超时未支付状态的订单，已处理订单不会重复释放容量。
"""

from __future__ import annotations

import argparse
import json
import sys

from app.core.logging import configure_logging
from app.core.db import SessionLocal
from app.modules.orders.lifecycle import expire_overdue_orders


def run_expire_orders(limit: int = 200) -> int:
    with SessionLocal() as session:
        return expire_overdue_orders(session, limit=limit)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(prog="python -m app.worker", description="素屿·暖焙后台维护任务")
    sub = parser.add_subparsers(dest="command", required=True)
    expire_parser = sub.add_parser("expire-orders", help="清理超时未支付订单并释放预占资源")
    expire_parser.add_argument("--limit", type=int, default=200, help="单次最多处理订单数（默认 200）")
    args = parser.parse_args(argv)

    if args.command == "expire-orders":
        if args.limit < 1 or args.limit > 5000:
            print("--limit 必须在 1 到 5000 之间", file=sys.stderr)
            return 2
        processed = run_expire_orders(limit=args.limit)
        print(json.dumps({"task": "expire-orders", "processed": processed}, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

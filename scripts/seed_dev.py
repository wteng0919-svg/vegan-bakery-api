"""开发环境演示数据初始化命令（production 下拒绝执行）。

用法：python -m scripts.seed_dev [--horizon-days 30] [--with-admin]
"""

from __future__ import annotations

import argparse
import sys

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.seed.service import seed_demo_data


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化开发/测试环境演示数据")
    parser.add_argument("--horizon-days", type=int, default=30, help="生成容量的未来天数（默认 30）")
    parser.add_argument("--with-admin", action="store_true", help="同时按 .env 初始化管理员账号（若不存在）")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.demo_seed_allowed:
        print("拒绝执行：演示种子数据只允许在 development/test 环境运行。", file=sys.stderr)
        return 2
    if args.horizon_days < 0 or args.horizon_days > 120:
        print("--horizon-days 必须在 0 到 120 之间", file=sys.stderr)
        return 2

    with SessionLocal() as session:
        try:
            counts = seed_demo_data(
                session,
                horizon_days=args.horizon_days,
                with_admin=args.with_admin or bool(settings.admin_bootstrap_username),
            )
            session.commit()
        except Exception:
            session.rollback()
            raise
    print("演示数据种子执行完成（幂等，可重复运行）：")
    for key, value in sorted(counts.items()):
        print(f"  {key}: +{value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

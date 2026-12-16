"""Seed demo farms. Usage: python -m app.seed"""

from __future__ import annotations

import logging
import sys

from .config import ConfigError, load_settings
from .factory import build_service


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        settings = load_settings(require_keys=True)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    service = build_service(settings)
    try:
        result = service.seed()
    finally:
        service.memory.close()
    print(f"Seeded farms: {', '.join(result['farms'])} ({result['memories']} memories retained)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Create (or with --reset, rebuild) the live demo workspace. See app.services.demo."""

from __future__ import annotations

import argparse
import json

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.demo import seed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true", help="delete and rebuild the demo workspace")
    args = parser.parse_args()
    with SessionLocal() as db:
        print(json.dumps(seed(db, get_settings(), reset=args.reset), indent=2, default=str))


if __name__ == "__main__":
    main()

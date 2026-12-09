import argparse
import getpass
import json
import logging

import uvicorn

from .collector import refresh
from .config import Settings
from .server import create_app
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Run the Format Watch feed and collector.")
    parser.add_argument("command", nargs="?", choices=("serve", "refresh"), default="serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--prompt-key", action="store_true", help="Read the Monid key without echo.")
    args = parser.parse_args()
    key = getpass.getpass("Monid API key: ") if args.prompt_key else None
    try:
        settings = Settings.from_env(key)
    except ValueError as error:
        parser.error(str(error))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    store = Store(settings.database)
    if args.command == "refresh":
        result = refresh(settings, store)
        print(json.dumps(result))
        return 0 if result["status"] == "updated" else 1
    uvicorn.run(create_app(settings, store), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

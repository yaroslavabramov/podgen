"""Serve the local Podgen interface. Configuration stays on this machine."""

import argparse

import uvicorn
from dotenv import load_dotenv

from podgen.web.app import create_app
from podgen.web.config import WebConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", required=True, help="Installation JSON: project, actor, objects, database_url, presets"
    )
    parser.add_argument("--env-file")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--enable-paid-actions", action="store_true")
    parser.add_argument("--enable-paid-previews", action="store_true")
    args = parser.parse_args()
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    config = WebConfig.load(
        args.config,
        enable_paid_actions=args.enable_paid_actions,
        enable_paid_previews=args.enable_paid_previews,
    )
    uvicorn.run(create_app(config), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()

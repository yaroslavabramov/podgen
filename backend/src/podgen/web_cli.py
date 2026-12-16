"""Serve one API process. Hosted installations require a trusted TLS terminator."""

import argparse
import json
from contextlib import ExitStack

import uvicorn
from dotenv import load_dotenv

from podgen.web.app import create_app, hosted_openapi
from podgen.web.config import WebConfig
from podgen.web.service import runtime, status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--config")
    mode.add_argument("--hosted-openapi", action="store_true", help="Print the hosted API schema and exit")
    runtime.service_arguments(parser)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--trusted-proxy", help="Comma-separated proxy IP addresses or CIDRs for hosted mode")
    args = parser.parse_args()
    if args.hosted_openapi:
        print(json.dumps(hosted_openapi(), indent=2))
        return
    with runtime.command_guard("service startup"):
        if args.env_file:
            load_dotenv(args.env_file, override=False)
        config = WebConfig.load(
            args.config,
            enable_paid_actions=args.enable_paid_actions,
            enable_paid_previews=args.enable_paid_previews,
        )
        if not config.hosted:
            if args.host not in ("127.0.0.1", "::1") or args.trusted_proxy:
                parser.error("Local installations only accept direct loopback connections.")
            uvicorn.run(create_app(config), host=args.host, port=args.port, proxy_headers=False)
            return
        runtime.configure_logging()
        proxies = runtime.trusted_proxy(args.trusted_proxy)
        app = create_app(config)
        with ExitStack() as stack:
            runtime.validate_services(app.state.database, app.state.objects)
            health = status.application(
                app.state.metrics, alive=lambda: status.responsive(app), ready=lambda: True
            )
            stack.enter_context(status.listen(health, args.status_host, args.status_port))
            uvicorn.run(
                app,
                host=args.host,
                port=args.port,
                proxy_headers=True,
                forwarded_allow_ips=proxies,
                log_config=None,
                access_log=False,
                server_header=False,
                limit_concurrency=max(64, 4 * config.traffic.concurrent_requests),
                timeout_keep_alive=5,
                timeout_graceful_shutdown=45,
            )


if __name__ == "__main__":
    main()

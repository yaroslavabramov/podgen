"""Operate a hosted workspace's credits and reconcile evidence using a trusted database connection."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from uuid import UUID

from podgen.domain.errors import ContractError
from podgen.persistence.database import Database
from podgen.runtime_config import runtime_value
from podgen.web.funding import ledger, treasury


def _amount(text):
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("expected decimal USD") from exc


def _arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for name in ("balance", "usage", "credit", "debit", "refund", "reconcile", "release", "confirm"):
        command = commands.add_parser(name)
        command.add_argument("--workspace", type=UUID, required=True)
        if name in ("credit", "debit", "refund", "release", "confirm"):
            command.add_argument("--operator", required=True)
            command.add_argument("--reason", required=True)
            command.add_argument("--operation-id", type=UUID, required=True)
        if name in ("reconcile", "confirm", "release"):
            command.add_argument("--admission", type=UUID, required=True)
        if name == "usage":
            command.add_argument("--job", type=UUID, required=True)
            command.add_argument("--preview", action="store_true")
            command.add_argument("--offset", type=int, default=0)
        if name == "balance":
            command.add_argument("--before", type=int)
        if name in ("credit", "debit"):
            command.add_argument("--credits", type=int, required=True)
        if name == "refund":
            command.add_argument("--capture", dest="reverses", type=UUID, required=True)
        if name == "confirm":
            command.add_argument("--action", required=True)
            command.add_argument("--physical-id", required=True)
            command.add_argument("--usd", type=_amount, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    options = vars(_arguments(argv))
    project = options.pop("workspace")
    operation = options.pop("operation")
    handlers = dict(
        balance=ledger.balance,
        usage=treasury.usage,
        release=treasury.release,
        confirm=treasury.confirm,
        reconcile=treasury.reconcile,
    )
    try:
        database = Database(runtime_value("PODGEN_DATABASE_URL"))
    except ContractError as exc:
        raise SystemExit(str(exc)) from exc
    try:
        with database.transaction() as tx:
            if operation in handlers:
                result = handlers[operation](tx, project, **options)
            else:
                result = ledger.adjust(tx, project, kind=operation, **options)
        print(json.dumps(result, default=str))
    except ContractError as exc:
        raise SystemExit(exc.code) from exc
    finally:
        database.engine.dispose()


if __name__ == "__main__":
    main()

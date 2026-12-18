"""Prepare and install an approved preset pack or administer hosted account access."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from podgen.domain.canonical import load_unique_json
from podgen.domain.errors import ContractError
from podgen.persistence.database import Database, one, query
from podgen.persistence.object_cleanup import sweep_storage
from podgen.persistence.repository import Repository
from podgen.persistence.storage_inventory import verify_restore
from podgen.runtime_config import runtime_value
from podgen.web import control
from podgen.web.bundles import Bundle, Installer, export
from podgen.web.config import WebConfig
from podgen.web.identity import memberships, sessions
from podgen.web.service import runtime
from podgen.web.storage import open_store


def export_pack(args):
    config = WebConfig.load(args.config)
    if config.hosted:
        raise ContractError("expected_operator_source_installation")
    database = Database(config.database_url, hide_parameters=True)
    objects = open_store(config.objects)
    try:
        repo = Repository(database, objects, config.actor)
        bundle = export(
            repo, config.project, config.presets, omit_duration_reference=args.omit_duration_reference
        )
        with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
            output.write(bundle.model_dump_json(indent=2))
        print("Browser fallback is disabled in exported source profiles. Local profiles are unchanged.")
        print("Review the private preset pack before deployment. SHA-256:", bundle.fingerprint)
    finally:
        objects.close()
        database.engine.dispose()


def install(database, bundle, expected):
    if bundle.fingerprint != expected:
        raise ContractError("workspace_bundle_mismatch")
    # Profile installation accepts no blob references and needs no storage credentials.
    installer = Installer(database, None, bundle, expected)
    cursor = None
    installed = 0
    while True:
        with database.read_transaction() as tx:
            batch = (
                query(
                    tx,
                    """SELECT project_id,actor_id FROM web_workspaces"""
                    + (" WHERE project_id>:cursor" if cursor else "")
                    + " ORDER BY project_id LIMIT 100",
                    cursor=cursor,
                )
                .mappings()
                .all()
            )
        if not batch:
            return installed
        for row in batch:
            with database.transaction() as tx:
                installed += installer(tx, row["project_id"], row["actor_id"])
        cursor = batch[-1]["project_id"]


def isolate_restore(database, *, database_name, expected_revision, operator, reason):
    """Only on a disconnected restore. Fence old commands even if the backup was paused."""
    with database.transaction() as tx:
        if one(tx, "SELECT current_database() AS name")["name"] != database_name:
            raise ContractError("restore_database_mismatch")
        state = control.change(
            tx,
            enabled=False,
            expected_revision=expected_revision,
            operator=operator,
            reason=reason,
            renew_pause=True,
        )
        counts = sessions.invalidate_restored(
            tx, operator=operator, reason=reason, revision=state["revision"]
        )
        return {**state, **counts}


@runtime.command_guard("platform setup")
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("export")
    build.add_argument("--config", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument(
        "--omit-duration-reference",
        action="store_true",
        help="Skip the preset recording measurement. Studio defaults still apply.",
    )
    deploy = sub.add_parser("install")
    deploy.add_argument("--pack", type=Path, required=True)
    deploy.add_argument("--bundle-hash", required=True)
    verify = sub.add_parser(
        "verify-storage", help="Read all objects of an isolated, quiescent hosted restore"
    )
    verify.add_argument("--config", type=Path, required=True)
    sweep = sub.add_parser("sweep-storage", help="Inspect unbound S3 versions, optionally retire them")
    sweep.add_argument("--config", type=Path, required=True)
    sweep.add_argument("--older-than-days", type=int, required=True)
    sweep.add_argument("--apply-to", metavar="BUCKET", help="Delete eligible versions in this exact bucket")
    sub.add_parser("spending-status")
    for name in ("suspend", "reinstate", "pause-spending", "resume-spending", "isolate-restore"):
        command = sub.add_parser(name)
        if name == "isolate-restore":
            command.add_argument("--database-name", required=True, help="Exact name of the isolated restore")
        if name.endswith("-spending") or name == "isolate-restore":
            command.add_argument("--expected-revision", type=int, required=True)
        else:
            command.add_argument("account_id", type=UUID)
        command.add_argument("--operator", required=True)
        command.add_argument("--reason", required=True)
    sub.add_parser("purge-expired")
    args = parser.parse_args(argv)
    if args.action == "export":
        return export_pack(args)
    database = Database(runtime_value("PODGEN_DATABASE_URL"), hide_parameters=True)
    try:
        if args.action == "install":
            pack = Bundle.model_validate(load_unique_json(args.pack.read_bytes())).check()
            print("Installed", install(database, pack, args.bundle_hash), "workspace packs")
        elif args.action in ("verify-storage", "sweep-storage"):
            config = WebConfig.load(args.config, worker=True)
            if not config.hosted:
                raise ContractError("expected_hosted_installation")
            objects = open_store(config.objects)
            try:
                if args.action == "verify-storage":
                    print(verify_restore(database, objects))
                else:
                    print(
                        json.dumps(
                            sweep_storage(
                                database,
                                objects,
                                older_than_days=args.older_than_days,
                                apply_to=args.apply_to,
                            )
                        )
                    )
            finally:
                objects.close()
        elif args.action == "spending-status":
            with database.read_transaction() as tx:
                print(json.dumps(control.current(tx)))
        elif args.action == "isolate-restore":
            print(
                isolate_restore(
                    database,
                    database_name=args.database_name,
                    expected_revision=args.expected_revision,
                    operator=args.operator,
                    reason=args.reason,
                )
            )
        elif args.action.endswith("-spending"):
            with database.transaction() as tx:
                result = control.change(
                    tx,
                    enabled=args.action == "resume-spending",
                    expected_revision=args.expected_revision,
                    operator=args.operator,
                    reason=args.reason,
                )
            print(json.dumps(result))
        elif args.action == "purge-expired":
            print("Purged", sessions.purge_expired(database), "expired secrets")
        else:
            changed = memberships.suspend(
                database,
                args.account_id,
                suspended=args.action == "suspend",
                operator=args.operator,
                reason=args.reason,
            )
            print("Account updated" if changed else "Account already in requested state")
    finally:
        database.engine.dispose()


if __name__ == "__main__":
    runtime.configure_logging()
    main()

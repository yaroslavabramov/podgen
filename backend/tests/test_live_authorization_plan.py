"""Bound authorization work by selected inputs under custom and prepared plans."""

import re

import pytest

from podgen.persistence.database import query
from podgen.persistence.execution.inputs import bind
from podgen.persistence.execution.live_query import authorization_sql
from tests.support.execution_input_sets import inputs


def visits(plan, relation):
    count = 0
    if plan.get("Relation Name") == relation:
        count = plan["Actual Loops"] * (plan["Actual Rows"] + plan.get("Rows Removed by Filter", 0))
    return count + sum(visits(child, relation) for child in plan.get("Plans", []))


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_live_authorization_skips_unrelated_withdrawals_and_past_changes(repo, scope, mode):
    project = scope[0]
    journal, root, _, source, blob = inputs(repo, scope, generation=True)
    bound = bind(
        repo, project, root["run_id"], [dict(purpose="evaluation", ref=source.model_dump(mode="json"))]
    )
    # Classifying the shared bytes must close generation without closing evaluation.
    journal.record(dict(bytes=blob.model_dump(mode="json")))
    sql = authorization_sql(1)
    names = ["single_set", "single_action", "p", "actor", "reader", "evaluation_roles"]
    for position, name in enumerate(names, 1):
        sql = re.sub(rf":{name}\b", f"${position}", sql)
    with repo.database.transaction() as tx:
        # Keep cardinality and planner statistics independent of other tests.
        for relation, values in (
            ("blob_access_revocations", "repeat(md5(n::text),2),gen_random_uuid(),'unrelated'"),
            ("execution_dependency_changes", "gen_random_uuid(),0"),
        ):
            query(
                tx, f"CREATE TEMP TABLE {relation} (LIKE public.{relation} INCLUDING INDEXES) ON COMMIT DROP"
            )
            query(tx, f"INSERT INTO {relation} SELECT :p,{values} FROM generate_series(1,4096) n", p=project)
            query(tx, f"ANALYZE {relation}")
        raw = tx.connection.driver_connection
        raw.execute("SET LOCAL plan_cache_mode=" + mode)
        raw.execute("PREPARE live_authorization(uuid,boolean,uuid,uuid,text,text[]) AS " + sql)
        try:
            call = (
                f"EXECUTE live_authorization('{bound['set_id']}',{{action}},'{project}','{repo.actor_id}',"
                "'evaluation',ARRAY['owner','evaluator','operator'])"
            )
            read = call.format(action="false")
            assert raw.execute(read).fetchone() == ([], True)
            assert raw.execute(call.format(action="true")).fetchone() == ([], False)
            plan = raw.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + read).fetchone()[0][0]["Plan"]
            assert 0 < visits(plan, "blob_access_revocations") < 32
            assert 0 < visits(plan, "execution_dependency_changes") < 32
            assert visits(plan, "execution_entries") < 32
            query(
                tx,
                "INSERT INTO blob_access_revocations VALUES(:p,:sha,gen_random_uuid(),'selected')",
                p=project,
                sha=blob.sha256,
            )
            assert raw.execute(read).fetchone() == ([], False)
        finally:
            raw.execute("DEALLOCATE live_authorization")

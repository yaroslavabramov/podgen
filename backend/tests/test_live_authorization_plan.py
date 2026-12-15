"""The live authorization query must compute its denial sets once under any plan."""

import re
from uuid import uuid4

from sqlalchemy import text

from podgen.persistence.execution.live_query import authorization_sql


def test_denial_sets_are_materialized_under_a_generic_plan(repo):
    # psycopg prepares a statement after five uses and PostgreSQL may then pick a generic plan.
    # Inlined, that plan rescanned execution_entries for every requirement row: 23 s per
    # authorization on a run with 3,480 requirements and 40K entries, against 2 ms.
    sql = authorization_sql(1)
    names = ["single_set", "single_action", "p", "actor", "reader", "evaluation_roles"]
    for position, name in enumerate(names, 1):
        sql = re.sub(rf":{name}\b", f"${position}", sql)
    with repo.database.engine.connect() as connection:
        raw = connection.connection.driver_connection
        raw.execute("SET plan_cache_mode=force_generic_plan")
        raw.execute("PREPARE live_authorization(uuid,boolean,uuid,uuid,text,text[]) AS " + sql)
        try:
            call = f"EXECUTE live_authorization('{uuid4()}',true,'{uuid4()}','{uuid4()}','evaluation',ARRAY['owner','evaluator','operator'])"
            plan = "\n".join(row[0] for row in raw.execute("EXPLAIN " + call).fetchall())
        finally:
            raw.execute("DEALLOCATE live_authorization")
            raw.execute("RESET plan_cache_mode")
        connection.execute(text("SELECT 1"))
    assert "CTE denied_identities" in plan and "CTE denied_entries" in plan
    # The entries table is read inside a CTE, never inside a per-row subplan.
    position = plan.index("execution_entries")
    assert "SubPlan" not in plan[plan.rindex("CTE ", 0, position) : position]

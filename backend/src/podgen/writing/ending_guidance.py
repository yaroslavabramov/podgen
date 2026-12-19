"""Ending descriptions for the planning and plan-review schemas."""


def describe(schema, stage):
    from .compact_editorial_descriptions import describe_planning
    from .planner_ending_descriptions import describe as describe_planner_ending

    if stage in ("plan", "plan-revise"):
        describe_planner_ending(schema)
    describe_planning(schema, stage)

"""Ending descriptions for the planning and plan-review schemas."""


def describe(schema, stage):
    from .closing_speech import describe as describe_closing_speech
    from .compact_editorial_descriptions import describe_planning
    from .ending_context_descriptions import describe as describe_ending_context
    from .planner_ending_descriptions import describe as describe_planner_ending

    describe_closing_speech(schema, stage)
    if stage in ("plan", "plan-revise"):
        describe_planner_ending(schema)
    describe_ending_context(schema, stage)
    describe_planning(schema, stage)

"""One compatibility model, with historical strict wires and a current checklist-free wire."""

LEGACY_FIELDS = {
    "PlanningAct": "limitations_to_voice",
    "PlanningEnding": "qualifications",
    "PlanningOutput": "limitations",
    "PlanningOutputV9": "limitations",
    "PlanningChoiceOutput": "limitations",
    "ScenePlanningOutput": "limitations",
    "PlanReviewOutput": "important_limits",
}


def planning_schema(schema):
    """Drop fields retired from the model-facing planning schema."""
    for name, field in LEGACY_FIELDS.items():
        definition = schema if schema.get("title") == name else schema.get("$defs", {}).get(name)
        if definition is None:
            continue
        properties = definition["properties"]
        properties.pop(field)
        required = set(definition.get("required", ())) - {field}
        definition["required"] = [key for key in properties if key in required]
    return schema

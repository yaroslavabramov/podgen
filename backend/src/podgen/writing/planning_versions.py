"""The model-facing planning output."""

from .planning_v9 import PlanningOutputV9


def planning_model():
    return PlanningOutputV9


def planning_snapshot(value):
    return PlanningOutputV9.model_validate(value)

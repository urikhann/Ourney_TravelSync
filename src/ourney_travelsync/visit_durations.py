"""Explicit prototype dwell rules, never represented as verified place facts."""
from .planning_categories import visit_role
from .tourism_policy import spa_duration

RULE_VERSION = "category-dwell-1.2"
DEFAULT_MINUTES = {
    "cafe": 45, "meal": 60, "evening": 60, "nature": 60, "history": 90, "art": 90,
    "shopping": 90, "activity": 60, "entertainment": 90, "relax": 60,
    "festival": 90, "other": 60,
}


def named_duration(name):
    """Name-based planning defaults, not verified venue requirements."""
    return spa_duration(name)


def default_duration(features, name=None, category=None, metadata=None):
    minutes = spa_duration(name, category, metadata)
    if minutes is not None:
        return minutes
    role, category = visit_role(features)
    return DEFAULT_MINUTES[role if role != "activity" else category]

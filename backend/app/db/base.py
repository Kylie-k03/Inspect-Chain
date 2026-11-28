"""Declarative base shared by every model file. Owner: P2.

Model files and owners:
  models_core.py   P2  (units, users, products, rule_sets, rules, batches, scans, signatures...)
  models_vision.py P1  (samples, label_queue, approvals, second_opinions, pending scans)
  models_buyer.py  P3  (batch_stats, rescans, history_imports, alerts, review_traces, ...)

All of them import `Base` from here. The hackathon build uses create_all, no migrations.

Hard rule for every model: hashed numbers (scores, percentages, thresholds) are TEXT
columns holding six-decimal strings. A REAL column silently turns "0.312500" into 0.3125.
"""

from __future__ import annotations

import importlib

from sqlalchemy import MetaData
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


MODEL_MODULES = (
    "backend.app.db.models_core",
    "backend.app.db.models_vision",
    "backend.app.db.models_buyer",
)


def import_models() -> list[str]:
    """Import every model module that exists so create_all sees its tables."""
    loaded = []
    for name in MODEL_MODULES:
        try:
            importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name != name:
                raise
            continue
        loaded.append(name)
    return loaded


def init_db(engine: Engine) -> list[str]:
    loaded = import_models()
    Base.metadata.create_all(engine)
    return loaded

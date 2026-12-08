from pathlib import Path

import yaml
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import Rule
from app.schemas import Band, RuleSchema, RuleUpdate


def to_columns(rule: RuleUpdate) -> dict:
    return {**rule.model_dump(exclude={"band"}), **rule.band.model_dump()}


def to_schema(rule: Rule) -> RuleSchema:
    columns = {column.name: getattr(rule, column.name) for column in Rule.__table__.c}
    band = Band(min_mhz=columns.pop("min_mhz"), max_mhz=columns.pop("max_mhz"))
    return RuleSchema(band=band, **columns)


def load_rules_file(session: Session, path: str) -> None:
    """Add rules from the file. Existing rules keep the changes made through the API."""
    content = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    for item in content.get("rules") or []:
        rule = RuleSchema.model_validate(item)
        session.execute(
            insert(Rule).values(**to_columns(rule)).on_conflict_do_nothing()
        )
    session.commit()

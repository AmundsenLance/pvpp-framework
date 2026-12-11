"""Owner-optional and versioned runtime-extension fields (P3E3-04; RD-244-04), generated from STAGE_FIELD_SCHEMA v1: every field the schema marks OPTIONAL, with its declared absence meaning and provenance.
The legacy registry name OWNER_OPTIONAL also stores explicitly labelled runtime extensions; it does not grant owner status. Every other field an operator reads is required; nothing else defaults."""
from .common import OWNER_OPTIONAL
from .schema import owner_optional_table

for _st, _entries in owner_optional_table().items():
    OWNER_OPTIONAL.setdefault(_st, {}).update(_entries)

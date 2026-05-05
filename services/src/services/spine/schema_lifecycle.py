"""Spine S4 Schema Lifecycle 命名空间。"""

from services import sqlite_schema as sqlite_schema
from services import sqlite_schema_guard as sqlite_schema_guard
from services.sqlite_schema import (
    assert_supported_schema_version,
    ensure_schema_versions_table,
    ensure_table_column,
    get_schema_version,
    record_schema_version,
)
from services.sqlite_schema_guard import (
    FAILURE_CATEGORY_METADATA,
    OUTPUT_SCHEMA_VERSION,
    SQLITE_CONNECT_INVENTORY,
    SOURCE_ROOTS,
    audit_repo,
    default_repo_root,
    main,
)

__all__ = [
    "FAILURE_CATEGORY_METADATA",
    "OUTPUT_SCHEMA_VERSION",
    "SOURCE_ROOTS",
    "SQLITE_CONNECT_INVENTORY",
    "assert_supported_schema_version",
    "audit_repo",
    "default_repo_root",
    "ensure_schema_versions_table",
    "ensure_table_column",
    "get_schema_version",
    "main",
    "record_schema_version",
    "sqlite_schema",
    "sqlite_schema_guard",
]

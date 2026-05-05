"""Heart/Spine namespace smoke tests."""

from __future__ import annotations

from services.heart import HeartContract, HeartFacade
from services.spine import approval_protocol, quota_registry, schema_lifecycle


def test_heart_and_spine_namespace_exports_are_importable():
    assert callable(quota_registry.resolve_quota_config)
    assert callable(approval_protocol.build_approval_request)
    assert callable(schema_lifecycle.ensure_schema_versions_table)
    assert callable(HeartContract.build_health_verdict)
    assert HeartFacade.__name__ == "HeartFacade"

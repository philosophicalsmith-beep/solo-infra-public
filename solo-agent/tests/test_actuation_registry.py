from solo_agent.control_plane.actuation_registry import build_actuation_registry_payload


def test_registry_contains_local_cli_probe_adapter():
    payload = build_actuation_registry_payload()

    adapter = payload["default_adapter"]
    assert adapter["adapter_name"] == "local_cli_probe"
    assert adapter["requires_approval"] is True
    assert adapter["allowed_operations"] == ["emit_probe_marker"]

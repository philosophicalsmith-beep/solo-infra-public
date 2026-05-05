from services.spine.actuation_policy import build_actuation_policy


def test_build_actuation_policy_exposes_boundary_and_forbidden_capabilities():
    policy = build_actuation_policy()

    assert policy["contract_name"] == "actuation_policy_v1"
    assert policy["boundary_mode"] == "local_allowlist_only"
    assert "arbitrary_shell" in policy["forbidden_capabilities"]
    assert "remote_network_write" in policy["forbidden_capabilities"]

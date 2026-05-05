from solo_agent.control_plane.actuation_status_bundle import build_actuation_status_bundle


def test_actuation_status_bundle_exposes_registry_and_recent_receipts(tmp_path):
    bundle = build_actuation_status_bundle(runtime_config={"state": {"fact_db": str(tmp_path / "fact.db")}})

    assert bundle["status"] == "ok"
    assert bundle["registry"]["default_adapter"]["adapter_name"] == "local_cli_probe"
    assert "recent_receipts" in bundle
    assert "recommended_tools" in bundle

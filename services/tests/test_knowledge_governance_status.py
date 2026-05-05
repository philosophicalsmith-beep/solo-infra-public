from services.app.knowledge.governance_status import effective_governance_status


def test_effective_governance_status_prefers_explicit_value():
    assert (
        effective_governance_status(
            {
                "governance_status": "under_review",
                "status": "review_pending",
                "authority_level": "formal",
            }
        )
        == "under_review"
    )


def test_effective_governance_status_maps_legacy_review_pending_to_candidate():
    assert effective_governance_status({"status": "review_pending"}) == "candidate"


def test_effective_governance_status_maps_shadow_to_held():
    assert effective_governance_status({"status": "shadow"}) == "held"


def test_effective_governance_status_promotes_formal_authority():
    assert effective_governance_status({"authority_level": "formal"}) == "promoted"


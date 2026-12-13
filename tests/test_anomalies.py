from sentinel import anomalies as A
from sentinel import metrics as M

CTX = {"active_share_p75": 0.10, "earners_share_p75": 0.20}


def build(m):
    metrics = M.subnet_metrics(m, spot_price=0.01, tao_usd=100.0)
    return metrics, M.health(metrics, CTX)


def codes(findings):
    return {f["code"] for f in findings}


def test_quiet_subnet_has_no_high_findings(metagraph):
    m = metagraph(
        num_uids=8,
        active=[True] * 8,
        permits=[True] * 4,
        stakes=[10] * 8,
        consensus=[30000] * 4 + [0] * 4,
        emission=[1] * 8,
        last_update=[999] * 8,
    )
    metrics, h = build(m)
    findings = A.detect(metrics, h, None, None)
    assert not [f for f in findings if f["severity"] == "high"]


def test_no_active_uids_is_high(metagraph):
    metrics, h = build(metagraph(num_uids=8, active=[False] * 8, permits=[True] * 2, stakes=[1] * 8))
    findings = A.detect(metrics, h)
    assert "no_active_uids" in codes(findings)
    assert findings[0]["severity"] == "high"


def test_epoch_stall_is_high(metagraph):
    metrics, h = build(metagraph(num_uids=8, permits=[True] * 2, tempo=99, blocks_since_last_step=500))
    assert "epoch_stall" in codes(A.detect(metrics, h))


def test_validator_monopoly(metagraph):
    metrics, h = build(
        metagraph(num_uids=8, permits=[True] * 5, stakes=[900, 10, 10, 10, 10, 0, 0, 0])
    )
    findings = A.detect(metrics, h)
    monopoly = [f for f in findings if f["code"] == "validator_monopoly"]
    assert monopoly and monopoly[0]["evidence"]["top_share"] > 0.9


def test_weight_mirroring_finding(metagraph):
    metrics, h = build(metagraph(num_uids=8, permits=[True] * 4, stakes=[1] * 8))
    mirror = {
        "validators_measured": 4,
        "mirrored_validators": 3,
        "mirrored_share": 0.75,
        "largest_cluster": 3,
        "clusters": [{"size": 3, "uids": [1, 2, 3]}],
    }
    findings = A.detect(metrics, h, mirror)
    found = [f for f in findings if f["code"] == "weight_mirroring"]
    assert found and found[0]["severity"] == "high"


def test_health_drop_uses_previous(metagraph):
    metrics, h = build(metagraph(num_uids=8, active=[True] * 8, permits=[True] * 2, stakes=[1] * 8))
    findings = A.detect(metrics, h, None, {"score": h["score"] + 20, "active_share": metrics["active_share"]})
    assert "health_drop" in codes(findings)


def test_severity_sorting(metagraph):
    metrics, h = build(metagraph(num_uids=8, active=[False] * 8, permits=[True] * 2, stakes=[1] * 8, blocks_since_last_step=500))
    findings = A.detect(metrics, h)
    order = [A.SEVERITY_ORDER[f["severity"]] for f in findings]
    assert order == sorted(order, reverse=True)


def test_every_finding_has_evidence(metagraph):
    metrics, h = build(metagraph(num_uids=8, active=[False] * 8, permits=[True] * 3, stakes=[100, 1, 1, 0, 0, 0, 0, 0]))
    for f in A.detect(metrics, h):
        assert f["title"] and f["detail"] and isinstance(f["evidence"], dict)

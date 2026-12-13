import math

from sentinel import metrics as M

CTX = {"active_share_p75": 0.10, "earners_share_p75": 0.20}


def test_gini_extremes():
    assert M.gini([5, 5, 5, 5]) == 0.0
    # zero holders are excluded: gini describes the spread among those paid
    assert M.gini([0, 0, 10]) == 1.0
    assert M.gini([]) == 0.0


def test_gini_matches_reference():
    vals = [1, 2, 3, 4]
    # textbook example: G = 0.25
    assert abs(M.gini(vals) - 0.25) < 1e-12


def test_normalized_hhi_bounds():
    assert M.normalized_hhi([1, 1, 1, 1]) == 0.0
    assert M.normalized_hhi([10, 0, 0, 0]) == 1.0
    assert 0 < M.normalized_hhi([5, 3, 2]) < 1


def test_subnet_metrics_price_and_emission(metagraph):
    m = metagraph(tao_in=1_000 * 10**9, alpha_in=100_000 * 10**9)
    out = M.subnet_metrics(m, spot_price=0.01, tao_usd=100.0)
    assert math.isclose(out["price_tao"], 0.01, rel_tol=1e-12)
    # 1 alpha out per block, 7200 blocks/day, $0.01 * $100
    assert math.isclose(out["emission_usd_day"], 1 * 7200 * 0.01 * 100.0, rel_tol=1e-9)
    assert abs(out["ema_gap"]) < 1e-6  # moving price set to the same 0.01 (I32F32 rounding)
    assert out["stake_usd"] > 0


def test_subnet_metrics_counts_validators(metagraph):
    m = metagraph(
        num_uids=4,
        active=[True, True, False, False],
        permits=[True, True, False, False],
        stakes=[100, 300, 0, 0],
    )
    out = M.subnet_metrics(m, spot_price=0.01, tao_usd=100.0)
    assert out["active_uids"] == 2
    assert out["active_share"] == 0.5
    assert out["validators"] == 2
    assert out["top_validator_share"] == 0.75
    # shares .75/.25 → raw HHI .625, rescaled between 2 holders → .25
    assert math.isclose(out["validator_stake_hhi"], 0.25)


def test_consensus_scaling(metagraph):
    m = metagraph(num_uids=2, permits=[True, True], stakes=[1, 1], consensus=[65535, 0])
    out = M.subnet_metrics(m, spot_price=0.01, tao_usd=100.0)
    assert math.isclose(out["consensus_mean"], 0.5)
    assert math.isclose(out["consensus_weighted"], 0.5)


def test_stale_validators(metagraph):
    m = metagraph(
        num_uids=2,
        permits=[True, True],
        block=1_000,
        activity_cutoff=100,
        last_update=[990, 500],
    )
    out = M.subnet_metrics(m, spot_price=0.01, tao_usd=100.0)
    assert out["stale_validators"] == 1


def test_health_penalises_collapse(metagraph):
    good = M.subnet_metrics(
        metagraph(num_uids=8, active=[True] * 8, permits=[True] * 4, stakes=[10] * 8, emission=[1] * 8),
        spot_price=0.01,
        tao_usd=100.0,
    )
    bad = M.subnet_metrics(
        metagraph(num_uids=8, active=[False] * 8, permits=[True] * 4, stakes=[1000, 1, 1, 1, 0, 0, 0, 0], emission=[0] * 8),
        spot_price=0.01,
        tao_usd=100.0,
    )
    hg = M.health(good, CTX)
    hb = M.health(bad, CTX)
    assert hg["score"] > hb["score"]
    assert hb["components"]["liveness"] == 0.0
    assert hb["components"]["reward_reach"] == 0.0


def test_weight_mirroring_finds_copies():
    weights = {
        "1": {"10": 0.5, "11": 0.3, "12": 0.2},
        "2": {"10": 0.5, "11": 0.3, "12": 0.2},  # exact copy of 1
        "3": {"10": 0.2, "11": 0.3, "12": 0.5},  # different
        "4": {"10": 0.1},                        # too few targets, ignored
    }
    out = M.weight_mirroring(weights, min_targets=2)
    assert out["identical_pairs"] == 1
    assert out["mirrored_validators"] == 2
    assert out["largest_cluster"] == 2
    assert out["clusters"][0]["uids"] == [1, 2]


def test_weight_mirroring_ignores_small_rows():
    weights = {"1": {"10": 1.0}, "2": {"10": 1.0}}
    out = M.weight_mirroring(weights, min_targets=5)
    assert out["validators_measured"] == 0
    assert out["clusters"] == []


def test_series_rolls_forward(metagraph):
    m = M.subnet_metrics(metagraph(), spot_price=0.01, tao_usd=100.0)
    h = M.health(m, CTX)
    first = M.append_series(None, {**m, **h}, limit=3)
    second = M.append_series({"series": first}, {**m, **h}, limit=3)
    assert len(second["score"]) == 2
    assert second["score"][-1] == h["score"]

"""Pure metric functions: raw chain reads in, analysis out.

Every number here is derived from on-chain state with the arithmetic spelled
out next to it, so the dashboard can show *why* a subnet scored what it did.
Nothing is estimated, sampled or synthesised.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

RAO = 1_000_000_000.0          # TAO / alpha base units
U16 = 65_535.0                 # SCALE u16 ratio used by consensus / incentive / dividends
EMA_SCALE = 2**32              # `SubnetMovingPrice` is stored as an I32F32 fixed point

# Bittensor targets one block every 12 seconds on finney.
DEFAULT_BLOCK_SECONDS = 12.0


# ---------------------------------------------------------------- helpers
def tao(rao: int | float) -> float:
    return float(rao) / RAO


def ratio_u16(value: int | float) -> float:
    return float(value) / U16


def safe_div(a: float, b: float, default: float = 0.0) -> float:
    return a / b if b else default


def gini(values: Sequence[float]) -> float:
    """Gini coefficient of a non-negative list (0 = equal, 1 = one holder)."""
    vals = sorted(float(v) for v in values if float(v) > 0)
    n = len(vals)
    if n == 0:
        return 0.0
    if n == 1:
        return 1.0
    total = math.fsum(vals)
    if total <= 0:
        return 0.0
    cum = 0.0
    weighted = 0.0
    for i, v in enumerate(vals, start=1):
        cum += v
        weighted += i * v
    return (2 * weighted) / (n * total) - (n + 1) / n


def normalized_hhi(values: Sequence[float]) -> float:
    """Herfindahl index rescaled to 0..1 (0 = evenly spread, 1 = one holder)."""
    vals = [float(v) for v in values if float(v) > 0]
    n = len(vals)
    if n <= 1:
        return 1.0 if n == 1 else 0.0
    total = math.fsum(vals)
    if total <= 0:
        return 0.0
    raw = math.fsum((v / total) ** 2 for v in vals)
    return max(0.0, min(1.0, (raw - 1.0 / n) / (1.0 - 1.0 / n)))


def weighted_mean(values: Iterable[float], weights: Iterable[float]) -> float:
    vs = list(values)
    ws = [max(0.0, float(w)) for w in weights]
    total = math.fsum(ws)
    if total <= 0:
        return safe_div(math.fsum(vs), len(vs))
    return math.fsum(v * w for v, w in zip(vs, ws)) / total


def percentile(values: Sequence[float], q: float) -> float:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return 0.0
    if len(vals) == 1:
        return vals[0]
    pos = max(0.0, min(1.0, q)) * (len(vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


# ---------------------------------------------------------------- metrics
def subnet_metrics(
    m: dict[str, Any],
    *,
    spot_price: float,
    tao_usd: float,
    block_seconds: float = DEFAULT_BLOCK_SECONDS,
) -> dict[str, Any]:
    """One subnet's numbers, straight from a `metagraph` runtime read."""
    netuid = int(m.get("netuid", 0))
    num_uids = int(m.get("num_uids") or 0)
    max_uids = int(m.get("max_uids") or 0)
    tempo = int(m.get("tempo") or 0)
    block = int(m.get("block") or 0)

    active = list(m.get("active") or [])
    permits = list(m.get("validator_permit") or [])
    last_update = list(m.get("last_update") or [])
    emission = list(m.get("emission") or [])
    dividends = list(m.get("dividends") or [])
    incentives = list(m.get("incentives") or [])
    consensus = list(m.get("consensus") or [])
    total_stake = list(m.get("total_stake") or [])
    alpha_stake = list(m.get("alpha_stake") or [])
    tao_stake = list(m.get("tao_stake") or [])
    hotkeys = list(m.get("hotkeys") or [])
    coldkeys = list(m.get("coldkeys") or [])
    identities = list(m.get("identities") or [])

    activity_cutoff = int(m.get("activity_cutoff") or 0)
    active_count = sum(1 for a in active if a)

    validator_uids = [i for i, p in enumerate(permits) if p]
    validator_count = len(validator_uids)
    v_stakes = [float(total_stake[i]) if i < len(total_stake) else 0.0 for i in validator_uids]
    v_stake_total = math.fsum(v_stakes)
    top_validator_share = max(v_stakes) / v_stake_total if v_stake_total else 0.0
    top_validator_uid = (
        validator_uids[v_stakes.index(max(v_stakes))] if v_stakes and max(v_stakes) > 0 else None
    )

    stale_cutoff = block - activity_cutoff if activity_cutoff and block else 0
    stale_validators = sum(
        1 for i in validator_uids if i < len(last_update) and last_update[i] < stale_cutoff
    )
    lags = [block - last_update[i] for i in validator_uids if i < len(last_update)]

    cons_vals = [ratio_u16(consensus[i]) if i < len(consensus) else 0.0 for i in validator_uids]
    # Stake-weighted: consensus only matters through the weight a validator can move.
    consensus_weighted = weighted_mean(cons_vals, v_stakes) if validator_uids else 0.0
    consensus_mean = safe_div(math.fsum(cons_vals), len(cons_vals)) if cons_vals else 0.0
    consensus_zero_permits = sum(1 for c in cons_vals if c <= 0)

    earners = [float(e) for e in emission if e]
    emission_gini = gini(earners) if earners else 0.0

    alpha_in = float(m.get("alpha_in") or 0)
    alpha_out = float(m.get("alpha_out") or 0)
    tao_in = float(m.get("tao_in") or 0)
    alpha_out_emission = float(m.get("alpha_out_emission") or 0)
    alpha_in_emission = float(m.get("alpha_in_emission") or 0)

    price_ema = 0.0
    moving = m.get("moving_price")
    if isinstance(moving, dict) and "bits" in moving:
        price_ema = float(moving["bits"]) / EMA_SCALE
    elif isinstance(moving, (int, float)):
        price_ema = float(moving) if moving < 10 else float(moving) / EMA_SCALE

    blocks_per_day = 86_400.0 / block_seconds
    emission_alpha_day = tao(alpha_out_emission + alpha_in_emission) * blocks_per_day
    paid_alpha_day = tao(alpha_out_emission) * blocks_per_day
    emission_usd_day = paid_alpha_day * spot_price * tao_usd

    total_stake_rao = math.fsum(float(x) for x in total_stake)
    stake_alpha = tao(total_stake_rao)
    stake_usd = stake_alpha * spot_price * tao_usd

    identity = m.get("identity") or {}
    if not isinstance(identity, dict):
        identity = {}

    return {
        "netuid": netuid,
        "name": (m.get("name") or f"Subnet {netuid}").strip() or f"Subnet {netuid}",
        "symbol": m.get("symbol") or "",
        "identity": {
            "name": identity.get("subnet_name") or "",
            "url": identity.get("subnet_url") or "",
            "github": identity.get("github_repo") or "",
            "discord": identity.get("discord") or "",
            "description": identity.get("description") or "",
        },
        "block": block,
        "owner_hotkey": m.get("owner_hotkey") or "",
        "owner_coldkey": m.get("owner_coldkey") or "",
        "registered_at": int(m.get("network_registered_at") or 0),
        "age_blocks": max(0, block - int(m.get("network_registered_at") or 0)) if block else 0,
        # participation
        "num_uids": num_uids,
        "max_uids": max_uids,
        "fill": safe_div(num_uids, max_uids),
        "active_uids": active_count,
        "active_share": safe_div(active_count, num_uids),
        "validators": validator_count,
        "validator_share": safe_div(validator_count, num_uids),
        "max_validators": int(m.get("max_validators") or 0),
        # validator health
        "validator_stake_hhi": normalized_hhi(v_stakes),
        "top_validator_share": top_validator_share,
        "top_validator_uid": top_validator_uid,
        "stale_validators": stale_validators,
        "stale_validator_share": safe_div(stale_validators, validator_count),
        "refresh_lag_median": percentile(lags, 0.5) if lags else 0,
        "refresh_lag_p90": percentile(lags, 0.9) if lags else 0,
        "activity_cutoff": activity_cutoff,
        # scoring / consensus
        "consensus_mean": consensus_mean,
        "consensus_weighted": consensus_weighted,
        "consensus_zero_permits": consensus_zero_permits,
        "emission_gini": emission_gini,
        "earners": len(earners),
        # tempo
        "tempo": tempo,
        "last_step": int(m.get("last_step") or 0),
        "blocks_since_last_step": int(m.get("blocks_since_last_step") or 0),
        # economics
        "price_tao": spot_price,
        "price_ema_tao": price_ema,
        "ema_gap": safe_div(spot_price - price_ema, price_ema) if price_ema else 0.0,
        "alpha_in": tao(alpha_in),
        "alpha_out": tao(alpha_out),
        "tao_in": tao(tao_in),
        "alpha_supply": tao(alpha_in + alpha_out),
        "market_cap_usd": tao(alpha_in + alpha_out) * spot_price * tao_usd,
        "stake_alpha": stake_alpha,
        "stake_usd": stake_usd,
        "emission_alpha_day": emission_alpha_day,
        "paid_alpha_day": paid_alpha_day,
        "emission_usd_day": emission_usd_day,
        "emission_alpha_block": tao(alpha_out_emission + alpha_in_emission),
        "volume_tao": tao(m.get("subnet_volume") or 0),
        "burn_tao": tao(m.get("burn") or 0),
        "min_burn_tao": tao(m.get("min_burn") or 0),
        "max_burn_tao": tao(m.get("max_burn") or 0),
        "difficulty": float(m.get("difficulty") or 0),
        # registration knobs
        "registration_allowed": bool(m.get("registration_allowed")),
        "pow_registration_allowed": bool(m.get("pow_registration_allowed")),
        "commit_reveal_weights": bool(m.get("commit_reveal_weights_enabled")),
        "immunity_period": int(m.get("immunity_period") or 0),
        "min_allowed_weights": int(m.get("min_allowed_weights") or 0),
        "kappa": float(m.get("kappa") or 0),
        "rho": float(m.get("rho") or 0),
        # raw arrays kept for drill-down rendering
        "_arrays": {
            "hotkeys": hotkeys,
            "coldkeys": coldkeys,
            "identities": identities,
            "emission": [float(x) for x in emission],
            "dividends": [ratio_u16(x) for x in dividends],
            "incentives": [ratio_u16(x) for x in incentives],
            "consensus": [ratio_u16(x) for x in consensus],
            "total_stake": [float(x) for x in total_stake],
            "alpha_stake": [float(x) for x in alpha_stake],
            "tao_stake": [float(x) for x in tao_stake],
            "active": [bool(x) for x in active],
            "validator_permit": [bool(x) for x in permits],
            "last_update": [int(x) for x in last_update],
        },
    }


def health(metrics: dict[str, Any], ctx: dict[str, float]) -> dict[str, Any]:
    """Transparent 0-100 health score with its five components.

    Each component is capped at 100 and the score is the weighted sum, so a
    reader can always reproduce it from the numbers on screen.

    weights: liveness 25, reward reach 20, decentralisation 20, freshness 15,
    economics 20.
    """
    # 1. Do miners actually participate? Scaled against the network's own
    #    75th percentile so a healthy network does not push everyone to 100.
    ref_active = max(ctx.get("active_share_p75", 0.05), 0.01)
    liveness = clamp(100.0 * safe_div(metrics["active_share"], ref_active))

    # 2. How much of the subnet is actually being paid? Emission is paid per
    #    epoch, so the share of UIDs with non-zero emission shows how widely the
    #    incentive actually reaches. Scaled against the network's p75.
    ref_earners = max(ctx.get("earners_share_p75", 0.15), 0.01)
    reward_reach = clamp(100.0 * safe_div(safe_div(metrics["earners"], max(1, metrics["num_uids"])), ref_earners))

    # 3. Is validator power spread out? (normalised HHI, 0 = even)
    decentralisation = clamp(100.0 * (1.0 - metrics["validator_stake_hhi"]))
    if metrics["validators"] <= 1:
        decentralisation = 0.0

    # 4. Are the permitted validators still setting weights inside the cutoff?
    freshness = clamp(100.0 * (1.0 - metrics["stale_validator_share"]))

    # 5. Is the subnet economically alive: priced, emitting, not at the burn ceiling?
    econ = 0.0
    if metrics["price_tao"] > 0:
        econ += 40
    if metrics["emission_alpha_block"] > 0:
        econ += 40
    if metrics["max_burn_tao"] > 0 and metrics["burn_tao"] < 0.98 * metrics["max_burn_tao"]:
        econ += 20
    economics = clamp(econ)

    components = {
        "liveness": round(liveness, 1),
        "reward_reach": round(reward_reach, 1),
        "decentralisation": round(decentralisation, 1),
        "freshness": round(freshness, 1),
        "economics": round(economics, 1),
    }
    total = (
        0.25 * components["liveness"]
        + 0.20 * components["reward_reach"]
        + 0.20 * components["decentralisation"]
        + 0.15 * components["freshness"]
        + 0.20 * components["economics"]
    )
    return {
        "score": round(total, 1),
        "grade": grade(total),
        "components": components,
        "weights": {
            "liveness": 0.25,
            "reward_reach": 0.20,
            "decentralisation": 0.20,
            "freshness": 0.15,
            "economics": 0.20,
        },
    }


def grade(score: float) -> str:
    if score >= 80:
        return "A"
    if score >= 65:
        return "B"
    if score >= 50:
        return "C"
    if score >= 35:
        return "D"
    return "F"


# ---------------------------------------------------------------- weights
def weight_mirroring(
    weights: dict[str, Any],
    *,
    min_targets: int = 5,
    threshold: float = 0.995,
    hotkeys: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Find validators whose weight vectors are near-identical ("vote mirroring").

    Copying another validator's weights is the cheapest way to farm incentive
    without evaluating miners, so clusters of identical rows are worth flagging.
    Cosine similarity on the normalised vectors, then union-find.
    """
    rows: dict[str, dict[str, float]] = {}
    for src, row in (weights or {}).items():
        if not isinstance(row, dict):
            continue
        clean = {str(dst): float(w) for dst, w in row.items() if float(w) > 0}
        if len(clean) >= min_targets:
            rows[str(src)] = clean

    uids = sorted(rows, key=lambda x: int(x) if x.isdigit() else 0)
    norms = {u: math.sqrt(math.fsum(w * w for w in rows[u].values())) for u in uids}
    parent = {u: u for u in uids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pairs: list[tuple[str, str, float]] = []
    for i, a in enumerate(uids):
        for b in uids[i + 1 :]:
            if norms[a] <= 0 or norms[b] <= 0:
                continue
            small, big = (rows[a], rows[b]) if len(rows[a]) <= len(rows[b]) else (rows[b], rows[a])
            dot = math.fsum(w * big.get(t, 0.0) for t, w in small.items())
            sim = dot / (norms[a] * norms[b])
            if sim >= threshold:
                pairs.append((a, b, sim))
                union(a, b)

    groups: dict[str, list[str]] = {}
    for u in uids:
        groups.setdefault(find(u), []).append(u)
    clusters = [g for g in groups.values() if len(g) > 1]
    clusters.sort(key=len, reverse=True)

    pair_sims = {(a, b): s for a, b, s in pairs}
    out_clusters = []
    for g in clusters[:12]:
        sims = [
            s
            for (a, b), s in pair_sims.items()
            if a in g and b in g
        ]
        out_clusters.append(
            {
                "size": len(g),
                "uids": sorted(int(u) for u in g),
                "hotkeys": [hotkeys[int(u)][:12] + "…" if hotkeys and int(u) < len(hotkeys) else "" for u in sorted(g, key=int)],
                "mean_similarity": round(weighted_mean(sims, [1] * len(sims)), 5) if sims else None,
                "targets": len(rows[g[0]]),
            }
        )

    mirrored = {u for g in clusters for u in g}
    return {
        "validators_measured": len(uids),
        "identical_pairs": len(pairs),
        "mirrored_validators": len(mirrored),
        "mirrored_share": safe_div(len(mirrored), len(uids)),
        "clusters": out_clusters,
        "largest_cluster": out_clusters[0]["size"] if out_clusters else 0,
    }


# ---------------------------------------------------------------- series
SERIES_FIELDS = ("score", "active_share", "consensus_weighted", "price_tao", "emission_usd_day", "stake_usd")


def append_series(previous: dict[str, Any] | None, current: dict[str, Any], limit: int = 144) -> dict[str, list[float]]:
    """Roll a subnet's history forward by one point (kept to `limit` points)."""
    series = dict((previous or {}).get("series") or {})
    point = {
        "score": current["score"],
        "active_share": round(current["active_share"], 5),
        "consensus_weighted": round(current["consensus_weighted"], 5),
        "price_tao": current["price_tao"],
        "emission_usd_day": round(current["emission_usd_day"], 2),
        "stake_usd": round(current["stake_usd"], 0),
    }
    for field in SERIES_FIELDS:
        history = list(series.get(field) or [])
        history.append(point[field])
        series[field] = history[-limit:]
    return series

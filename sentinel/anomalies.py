"""Rule engine: turn a subnet's numbers into named, evidenced findings.

Each rule states a condition that is true of the chain right now, plus the
numbers that make it true. Nothing here is a prediction; a finding is a claim
someone can check against the same snapshot.
"""

from __future__ import annotations

from typing import Any

SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}


def _finding(code: str, severity: str, title: str, detail: str, evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "title": title,
        "detail": detail,
        "evidence": evidence,
    }


def detect(
    m: dict[str, Any],
    h: dict[str, Any],
    mirroring: dict[str, Any] | None = None,
    prev: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """All findings for one subnet, most severe first."""
    out: list[dict[str, Any]] = []
    validators = m["validators"]
    num_uids = m["num_uids"]

    if num_uids > 0 and m["active_uids"] == 0:
        out.append(
            _finding(
                "no_active_uids",
                "high",
                "No UID is signalling activity",
                f"0 of {num_uids} UIDs are inside the {m['activity_cutoff']}-block "
                "activity cutoff, so nothing is being scored this epoch.",
                {"active_uids": 0, "num_uids": num_uids, "cutoff": m["activity_cutoff"]},
            )
        )
    elif num_uids >= 32 and m["active_share"] < 0.03:
        out.append(
            _finding(
                "thin_participation",
                "medium",
                "Participation is thin",
                f"{m['active_uids']} of {num_uids} UIDs are active "
                f"({m['active_share'] * 100:.1f}%), below the 3% floor this rule uses.",
                {"active_uids": m["active_uids"], "num_uids": num_uids, "active_share": round(m["active_share"], 4)},
            )
        )

    if validators >= 5 and m["top_validator_share"] > 0.5:
        out.append(
            _finding(
                "validator_monopoly",
                "high",
                "One validator holds most validator stake",
                f"UID {m['top_validator_uid']} holds {m['top_validator_share'] * 100:.1f}% of all "
                f"validator stake across {validators} permitted validators.",
                {
                    "top_uid": m["top_validator_uid"],
                    "top_share": round(m["top_validator_share"], 4),
                    "validators": validators,
                    "hhi": round(m["validator_stake_hhi"], 4),
                },
            )
        )
    elif validators >= 5 and m["top_validator_share"] > 0.35:
        out.append(
            _finding(
                "validator_concentration",
                "medium",
                "Validator stake is concentrated",
                f"UID {m['top_validator_uid']} holds {m['top_validator_share'] * 100:.1f}% of validator stake.",
                {"top_uid": m["top_validator_uid"], "top_share": round(m["top_validator_share"], 4)},
            )
        )

    if mirroring and mirroring["validators_measured"] >= 2 and mirroring["largest_cluster"] >= 2:
        size = mirroring["largest_cluster"]
        sev = "high" if (size >= 3 or mirroring["mirrored_share"] > 0.5) else "medium"
        out.append(
            _finding(
                "weight_mirroring",
                sev,
                "Validators publish near-identical weights",
                f"{mirroring['mirrored_validators']} of {mirroring['validators_measured']} weight-setting "
                f"validators fall into {len(mirroring['clusters'])} cluster(s) of cosine similarity "
                f">0.995; the largest has {size} members. Copying a top validator's weights is the "
                "cheapest way to farm incentive without evaluating miners.",
                {
                    "largest_cluster": size,
                    "mirrored_validators": mirroring["mirrored_validators"],
                    "validators_measured": mirroring["validators_measured"],
                    "clusters": mirroring["clusters"][:3],
                },
            )
        )

    if validators and m["consensus_zero_permits"] == validators:
        out.append(
            _finding(
                "consensus_absent",
                "low",
                "No validator reports consensus",
                f"All {validators} permitted validators return consensus 0, so Yuma has nothing to "
                "rank miners on for this epoch.",
                {"validators": validators},
            )
        )
    elif validators >= 3 and m["consensus_weighted"] < 0.15:
        out.append(
            _finding(
                "consensus_collapse",
                "medium",
                "Consensus is unusually low",
                f"Stake-weighted consensus is {m['consensus_weighted']:.3f} across {validators} "
                "permitted validators (this rule fires below 0.15).",
                {"consensus_weighted": round(m["consensus_weighted"], 4), "validators": validators},
            )
        )

    if validators >= 3 and m["stale_validator_share"] > 0.3:
        out.append(
            _finding(
                "stale_validators",
                "medium",
                "Permitted validators stopped setting weights",
                f"{m['stale_validators']} of {validators} permitted validators last set weights more "
                f"than {m['activity_cutoff']} blocks ago.",
                {"stale": m["stale_validators"], "validators": validators},
            )
        )

    # Root (netuid 0) has no miner emission epoch of its own, so "stalled epoch"
    # would fire on it forever without meaning anything.
    if m["netuid"] != 0 and m["tempo"] > 0 and m["blocks_since_last_step"] > 2 * m["tempo"]:
        out.append(
            _finding(
                "epoch_stall",
                "high",
                "Epoch has not stepped in two tempos",
                f"{m['blocks_since_last_step']} blocks since the last epoch step with a tempo of "
                f"{m['tempo']}; emission is not being distributed.",
                {"blocks_since_last_step": m["blocks_since_last_step"], "tempo": m["tempo"]},
            )
        )

    if m["price_ema_tao"] > 0 and abs(m["ema_gap"]) > 0.05:
        sev = "medium" if abs(m["ema_gap"]) > 0.15 else "low"
        out.append(
            _finding(
                "price_dislocation",
                sev,
                "Spot price is off its moving price",
                f"Spot {m['price_tao']:.6f} TAO vs EMA {m['price_ema_tao']:.6f} TAO "
                f"({m['ema_gap'] * 100:+.1f}%).",
                {"spot": m["price_tao"], "ema": m["price_ema_tao"], "gap": round(m["ema_gap"], 4)},
            )
        )

    if m["emission_alpha_block"] <= 0:
        out.append(
            _finding(
                "emission_off",
                "medium",
                "Subnet is not emitting",
                "Both pool-side and participant-side alpha emission read 0 for this block.",
                {"alpha_out_emission": m["paid_alpha_day"], "emission_alpha_block": m["emission_alpha_block"]},
            )
        )

    if m["max_burn_tao"] > 0 and m["burn_tao"] >= 0.95 * m["max_burn_tao"]:
        out.append(
            _finding(
                "burn_at_ceiling",
                "medium",
                "Registration price is at its ceiling",
                f"Burn is {m['burn_tao']:.4f} TAO against a max of {m['max_burn_tao']:.4f} TAO, so "
                "new miners are priced out until demand cools.",
                {"burn_tao": m["burn_tao"], "max_burn_tao": m["max_burn_tao"]},
            )
        )

    if not m["registration_allowed"]:
        out.append(
            _finding(
                "registration_closed",
                "info",
                "Registration is closed",
                "The subnet currently rejects new registrations.",
                {"registration_allowed": False},
            )
        )

    # ---- change since the previous snapshot -------------------------
    if prev:
        prev_score = prev.get("score")
        if prev_score is not None and prev_score - h["score"] >= 10:
            out.append(
                _finding(
                    "health_drop",
                    "high",
                    "Health score dropped sharply",
                    f"Score fell {prev_score:.1f} → {h['score']:.1f} since the previous snapshot.",
                    {"previous": prev_score, "current": h["score"]},
                )
            )
        prev_active = prev.get("active_share")
        if prev_active and m["active_share"] < prev_active * 0.5:
            out.append(
                _finding(
                    "participation_halved",
                    "medium",
                    "Active UID count halved",
                    f"{prev_active * 100:.1f}% → {m['active_share'] * 100:.1f}% of UIDs active since the "
                    "previous snapshot.",
                    {"previous": round(prev_active, 4), "current": round(m["active_share"], 4)},
                )
            )

    out.sort(key=lambda f: SEVERITY_ORDER.get(f["severity"], 0), reverse=True)
    return out


def worst(findings: list[dict[str, Any]]) -> str | None:
    if not findings:
        return None
    return max(findings, key=lambda f: SEVERITY_ORDER.get(f["severity"], 0))["severity"]


def summarize(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = {k: 0 for k in SEVERITY_ORDER}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return counts

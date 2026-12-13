"""Snapshot builder: chain → analysis → JSON files the site and CLI read."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import __version__
from .anomalies import detect, summarize, worst
from .chain import Chain
from .metrics import (
    append_series,
    grade,
    health,
    percentile,
    subnet_metrics,
    weight_mirroring,
)

log = logging.getLogger("sentinel.collect")

DETAIL_NEURONS = 16
DETAIL_VALIDATORS = 128


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        with path.open() as fh:
            return json.load(fh)
    except Exception:
        return None


def _write_json(path: Path, payload: Any, *, compact: bool = False) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, separators=(",", ":") if compact else None, ensure_ascii=False)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)
    return len(text)


async def collect(
    out_dir: Path,
    previous_dir: Path | None = None,
    *,
    endpoints: Iterable[str] | None = None,
    netuids: list[int] | None = None,
    concurrency: int = 12,
) -> dict[str, Any]:
    started = time.time()
    chain = Chain(endpoints=list(endpoints) if endpoints else None, concurrency=concurrency)
    await chain.connect()
    try:
        reference = await chain.read("tao_usd_price")
        prices = await chain.read("alpha_prices")
        states = await chain.read("subnet_states")
        try:
            block_seconds = float(await chain.read("block_time"))
        except Exception:
            block_seconds = 12.0

        if netuids is None:
            netuids = sorted(int(k) for k in states.keys())
        log.info("sweeping %s subnets over %s", len(netuids), chain.endpoint)

        metagraphs = await chain.read_many("metagraph", "netuid", netuids)
        weights = await chain.read_many("weights", "netuid", netuids)
    finally:
        await chain.close()

    ok = {k: v for k, v in metagraphs.items() if isinstance(v, dict)}
    failed = [k for k, v in metagraphs.items() if not isinstance(v, dict)]
    if failed:
        log.warning("subnets without data: %s", failed)

    block = max((int(m.get("block") or 0) for m in ok.values()), default=0)
    tao_usd = float((reference or {}).get("accepted_usd") or 0.0)

    # first pass: metrics only, so network-relative context can be computed
    base: dict[int, dict[str, Any]] = {}
    for netuid, m in ok.items():
        spot = float((prices or {}).get(netuid, 0.0) or 0.0)
        base[int(netuid)] = subnet_metrics(m, spot_price=spot, tao_usd=tao_usd, block_seconds=block_seconds)

    ctx = {
        "active_share_p75": percentile([b["active_share"] for b in base.values()], 0.75),
        "active_share_p50": percentile([b["active_share"] for b in base.values()], 0.50),
        "consensus_p50": percentile([b["consensus_weighted"] for b in base.values()], 0.50),
        "earners_share_p75": percentile(
            [b["earners"] / max(1, b["num_uids"]) for b in base.values()], 0.75
        ),
    }

    subnets_out: list[dict[str, Any]] = []
    anomalies_out: list[dict[str, Any]] = []
    details_written = 0

    for netuid in sorted(base):
        m = base[netuid]
        arrays = m.pop("_arrays")
        h = health(m, ctx)

        w = weights.get(netuid)
        mirror = weight_mirroring(w if isinstance(w, dict) else {}, hotkeys=arrays["hotkeys"])

        prev_file = (previous_dir / "subnets" / f"{netuid}.json") if previous_dir else None
        prev_doc = _read_json(prev_file) if prev_file else None
        prev_point = None
        if prev_doc and isinstance(prev_doc.get("series"), dict):
            series = prev_doc["series"]
            if series.get("score"):
                prev_point = {
                    "score": series["score"][-1],
                    "active_share": (series.get("active_share") or [None])[-1],
                }

        findings = detect(m, h, mirror, prev_point)
        series = append_series(prev_doc, {**m, **h})

        m.update(
            {
                "health": h,
                "anomalies": findings,
                "anomaly_counts": summarize(findings),
                "worst_severity": worst(findings),
                "series": series,
                "state": (states or {}).get(netuid) or (states or {}).get(str(netuid)) or "",
            }
        )

        validators = []
        for uid, permit in enumerate(arrays["validator_permit"]):
            if not permit:
                continue
            stake = arrays["total_stake"][uid] if uid < len(arrays["total_stake"]) else 0.0
            validators.append(
                {
                    "uid": uid,
                    "hotkey": arrays["hotkeys"][uid] if uid < len(arrays["hotkeys"]) else "",
                    "stake_alpha": round(stake / 1e9, 6),
                    "stake_share": round(stake / max(1.0, m["stake_alpha"] * 1e9), 6),
                    "consensus": round(arrays["consensus"][uid], 4) if uid < len(arrays["consensus"]) else 0.0,
                    "incentive": round(arrays["incentives"][uid], 4) if uid < len(arrays["incentives"]) else 0.0,
                    "dividends": round(arrays["dividends"][uid], 4) if uid < len(arrays["dividends"]) else 0.0,
                    "emission_alpha": round(arrays["emission"][uid] / 1e9, 6) if uid < len(arrays["emission"]) else 0.0,
                    "active": bool(arrays["active"][uid]) if uid < len(arrays["active"]) else False,
                    "lag": (block - arrays["last_update"][uid]) if uid < len(arrays["last_update"]) else None,
                }
            )
        validators.sort(key=lambda v: v["stake_alpha"], reverse=True)

        miners = []
        for uid in range(min(m["num_uids"], len(arrays["emission"]))):
            if arrays["validator_permit"][uid]:
                continue
            miners.append(
                {
                    "uid": uid,
                    "hotkey": arrays["hotkeys"][uid] if uid < len(arrays["hotkeys"]) else "",
                    "emission_alpha": round(arrays["emission"][uid] / 1e9, 6),
                    "incentive": round(arrays["incentives"][uid], 4),
                    "stake_alpha": round(arrays["total_stake"][uid] / 1e9, 6),
                    "active": bool(arrays["active"][uid]),
                }
            )
        miners.sort(key=lambda n: n["emission_alpha"], reverse=True)

        detail = dict(m)
        detail["validators_detail"] = validators[:DETAIL_VALIDATORS]
        detail["miners_detail"] = miners[:DETAIL_NEURONS]
        detail["mirroring"] = mirror
        detail["generated_at"] = _now().isoformat(timespec="seconds")
        detail["chain"] = {"network": "finney", "block": block, "tao_usd": tao_usd}
        _write_json(out_dir / "subnets" / f"{netuid}.json", detail, compact=True)
        details_written += 1

        subnets_out.append(
            {
                "netuid": netuid,
                "name": m["name"],
                "symbol": m["symbol"],
                "state": m["state"],
                "score": h["score"],
                "grade": h["grade"],
                "components": h["components"],
                "active_uids": m["active_uids"],
                "num_uids": m["num_uids"],
                "active_share": round(m["active_share"], 4),
                "validators": m["validators"],
                "validator_stake_hhi": round(m["validator_stake_hhi"], 4),
                "top_validator_share": round(m["top_validator_share"], 4),
                "consensus_weighted": round(m["consensus_weighted"], 4),
                "price_tao": m["price_tao"],
                "ema_gap": round(m["ema_gap"], 4),
                "stake_usd": round(m["stake_usd"], 0),
                "emission_usd_day": round(m["emission_usd_day"], 2),
                "burn_tao": round(m["burn_tao"], 6),
                "tempo": m["tempo"],
                "blocks_since_last_step": m["blocks_since_last_step"],
                "registered_at": m["registered_at"],
                "anomalies": len(findings),
                "worst": m["worst_severity"],
                "clusters": mirror.get("largest_cluster", 0),
                "mirrored": mirror.get("mirrored_validators", 0),
                "url": m["identity"]["url"],
            }
        )

        for f in findings:
            anomalies_out.append(
                {
                    "netuid": netuid,
                    "name": m["name"],
                    **f,
                }
            )

    anomalies_out.sort(
        key=lambda f: (
            {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}.get(f["severity"], 0),
            -f["netuid"],
        ),
        reverse=True,
    )

    network = {
        "subnets": len(subnets_out),
        "started_subnets": sum(1 for s in subnets_out if s["state"] == "started"),
        "active_uids": sum(s["active_uids"] for s in subnets_out),
        "total_uids": sum(s["num_uids"] for s in subnets_out),
        "validators": sum(s["validators"] for s in subnets_out),
        "stake_usd": round(sum(s["stake_usd"] for s in subnets_out), 0),
        "emission_usd_day": round(sum(s["emission_usd_day"] for s in subnets_out), 2),
        "median_score": percentile([s["score"] for s in subnets_out], 0.5),
        "anomalies": summarize(anomalies_out),
        "mirrored_validators": sum(s["mirrored"] for s in subnets_out),
    }

    overview = {
        "schema": 1,
        "version": __version__,
        "generated_at": _now().isoformat(timespec="seconds"),
        "block": block,
        "chain": "finney",
        "endpoint": chain.endpoint,
        "block_seconds": block_seconds,
        "tao_usd": tao_usd,
        "tao_usd_feed": {
            "oracle": (reference or {}).get("oracle", ""),
            "fed_at": (reference or {}).get("fed_at", 0),
            "blocks_since_last_feed": (reference or {}).get("blocks_since_last_feed", 0),
        },
        "network": network,
        "context": {k: round(v, 5) for k, v in ctx.items()},
        "collect_seconds": round(time.time() - started, 1),
        "subnets": subnets_out,
    }

    _write_json(out_dir / "overview.json", overview, compact=True)
    _write_json(out_dir / "anomalies.json", {"generated_at": overview["generated_at"], "block": block, "items": anomalies_out}, compact=True)
    _write_json(
        out_dir / "run.json",
        {
            "generated_at": overview["generated_at"],
            "block": block,
            "endpoint": chain.endpoint,
            "duration_s": overview["collect_seconds"],
            "subnets": len(subnets_out),
            "details": details_written,
            "anomalies": len(anomalies_out),
        },
        compact=True,
    )
    return overview


def run(out: str | Path, previous: str | Path | None = None, **kwargs: Any) -> dict[str, Any]:
    logging.basicConfig(level=os.environ.get("SENTINEL_LOG", "INFO"), format="%(levelname)s %(name)s: %(message)s")
    return asyncio.run(
        collect(
            Path(out),
            Path(previous) if previous else None,
            **kwargs,
        )
    )

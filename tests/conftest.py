"""Fixture builders so the analysis can be tested without a chain connection."""

from __future__ import annotations

import pytest


def build_metagraph(
    netuid: int = 7,
    *,
    num_uids: int = 4,
    active: list[bool] | None = None,
    permits: list[bool] | None = None,
    stakes: list[int] | None = None,
    consensus: list[int] | None = None,
    emission: list[int] | None = None,
    last_update: list[int] | None = None,
    block: int = 1_000,
    activity_cutoff: int = 100,
    tempo: int = 99,
    blocks_since_last_step: int = 10,
    tao_in: int = 1_000 * 10**9,
    alpha_in: int = 100_000 * 10**9,
    alpha_out: int = 20_000 * 10**9,
    alpha_out_emission: int = 10**9,
    alpha_in_emission: int = 10**7,
    burn: int = 5_000_000,
    max_burn: int = 10**11,
    moving_price_bits: int = int(0.01 * 2**32),
    registration_allowed: bool = True,
) -> dict:
    n = num_uids
    active = active or [True] * n
    permits = permits or [False] * n
    stakes = stakes or [10**12] * n
    consensus = consensus or [0] * n
    emission = emission or [0] * n
    last_update = last_update or [block - 1] * n
    return {
        "netuid": netuid,
        "name": f"Testnet {netuid}",
        "symbol": "α",
        "block": block,
        "network_registered_at": block - 500,
        "tempo": tempo,
        "last_step": block - blocks_since_last_step,
        "blocks_since_last_step": blocks_since_last_step,
        "num_uids": n,
        "max_uids": 256,
        "active": active,
        "validator_permit": permits,
        "last_update": last_update,
        "emission": emission,
        "dividends": [0] * n,
        "incentives": [0] * n,
        "consensus": consensus,
        "total_stake": stakes,
        "alpha_stake": stakes,
        "tao_stake": [0] * n,
        "hotkeys": [f"5Hotkey{netuid}{i:03d}" for i in range(n)],
        "coldkeys": [f"5Coldkey{netuid}{i:03d}" for i in range(n)],
        "identities": [None] * n,
        "tao_in": tao_in,
        "alpha_in": alpha_in,
        "alpha_out": alpha_out,
        "alpha_out_emission": alpha_out_emission,
        "alpha_in_emission": alpha_in_emission,
        "subnet_volume": 0,
        "burn": burn,
        "min_burn": burn,
        "max_burn": max_burn,
        "difficulty": 10**7,
        "registration_allowed": registration_allowed,
        "pow_registration_allowed": False,
        "commit_reveal_weights_enabled": False,
        "immunity_period": 7200,
        "min_allowed_weights": 1,
        "activity_cutoff": activity_cutoff,
        "max_validators": 64,
        "moving_price": {"bits": moving_price_bits},
        "rho": 10,
        "kappa": 32767,
        "identity": {"subnet_name": f"Testnet {netuid}", "subnet_url": "", "github_repo": "", "description": ""},
        "owner_hotkey": "5Owner",
        "owner_coldkey": "5Owner",
    }


@pytest.fixture(name="metagraph")
def metagraph_fixture():
    """A callable fixture: `metagraph(netuid=7, ...)` returns a chain-shaped dict."""
    return build_metagraph

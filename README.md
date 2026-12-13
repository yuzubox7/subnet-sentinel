# Subnet Sentinel

**Health, emission and consensus-anomaly monitoring for every Bittensor subnet — computed from chain state, not from a dashboard vendor's cache.**

Live dashboard: **https://subnet-sentinel.yuzubox.workers.dev**  
Project page + demo video: **https://yuzubox7.github.io/subnet-sentinel/**  
Demo video (2:24, MP4): **https://yuzubox7.github.io/subnet-sentinel/demo.mp4**

![Fleet view](docs/screenshots/01-fleet.png)

Bittensor has ~140 subnets, each its own incentive market with its own tempo, registration
price, validator set and scoring behaviour. When one drifts — miners stop signalling, one
validator absorbs the stake, validators start copying each other's weights, the epoch stops
stepping — the people who need to know (subnet owners, validators, delegators) find out late,
from a table of raw numbers that nobody reads. Subnet Sentinel turns the same chain reads into a
score with its five components exposed, a severity-ranked finding feed with the evidence inline,
and a per-subnet page you can act on.

Built for the **2026 Bittensor Global Hackathon**, *Developer Tools & Infrastructure* track.

---

## What it does

| Surface | What you get |
| --- | --- |
| **Fleet table** | All 138 subnets, scored 0–100 with a letter grade, sortable by score, active share, validator count, emission value or flag count. Filter by name or grade band. |
| **Findings feed** | Rule hits ranked by severity, each with the numbers that triggered it. Click through to the subnet. |
| **Subnet page** | Score components, health sparkline, every finding with its evidence, validators by stake (with stake share, consensus and weight-refresh lag), weight-mirroring clusters, top earning miners. |
| **Live chain header** | The block height in the header streams from `finney` over WebSocket while you read, and shows how far the snapshot is behind the chain. |
| **CLI** | `sentinel snapshot`, `ls`, `show`, `anomalies`, `watch`, `serve` — the same engine from a terminal, which is how most subnet operators will actually use it. |
| **JSON API** | `/api/overview.json`, `/api/anomalies.json`, `/api/subnets/{netuid}.json` — every number on screen is available to scripts and alerting. |

![Subnet detail](docs/screenshots/03-subnet.png)

---

## Why the score is trustworthy

A monitoring tool that hides its arithmetic is a tool nobody can argue with, which in Bittensor
(where the incentive *is* the product) is a bug. So the score is a fixed, printed weighting of
five readings:

| Component | Weight | Definition |
| --- | --- | --- |
| `liveness` | 25% | Active UIDs ÷ UIDs, scaled against the network's 75th percentile. "Active" is the chain's own 4,950-block axon cutoff. |
| `reward_reach` | 20% | UIDs with non-zero emission last epoch ÷ UIDs, scaled against the network's 75th percentile. |
| `decentralisation` | 20% | 1 − normalised HHI of validator stake (0 = evenly spread, 1 = one holder). |
| `freshness` | 15% | Share of permitted validators that last set weights inside `activity_cutoff`. |
| `economics` | 20% | Priced (spot > 0) + emitting + registration burn below 98% of its ceiling. |

Every subnet page prints those five component scores, so any reader can recompute the total by
hand and disagree with it in a specific place. The score is a lens, not an oracle: the findings
are the product, the score is the sort order.

## Findings (the rule engine)

Each rule is a claim about chain state at the snapshot block, with its evidence attached:

- `no_active_uids` / `thin_participation` — nothing is inside the activity cutoff, so nothing is being scored.
- `validator_monopoly` / `validator_concentration` — one UID holds more than 50% (35%) of validator stake.
- `weight_mirroring` — validators whose weight rows have cosine similarity ≥ 0.995. Copying another validator's weights is the cheapest way to farm incentive without evaluating miners; whether by copy or by shared scoring code, miner scores collapse to one opinion.
- `consensus_absent` / `consensus_collapse` — permitted validators report zero or near-zero consensus, so Yuma has little to rank on.
- `stale_validators` — permitted validators stopped setting weights past the cutoff.
- `epoch_stall` — no epoch step in two tempos: emission is not being distributed.
- `price_dislocation` — spot price more than 5% off the subnet's moving price (EMA).
- `emission_off`, `burn_at_ceiling`, `registration_closed` — economic state of the registration market.
- `health_drop`, `participation_halved` — change against the previous snapshot, which is what turns a snapshot into monitoring.

Severity is fixed per rule (critical → info) and every finding carries a `code`, so downstream
alerting can route on it.

---

## Quick start

Python 3.10+. No Node, no bundler, no database.

```bash
git clone https://github.com/yuzubox7/subnet-sentinel.git
cd subnet-sentinel

python3 -m venv .venv && source .venv/bin/activate
pip install -e .            # installs the `sentinel` command

sentinel snapshot --out data        # ~15 s: 138 subnets, metagraphs + weight matrices
sentinel ls --sort score --limit 20
sentinel show 64
sentinel anomalies --severity high
sentinel watch 64 --interval 30     # live, straight from chain

sentinel serve --data data          # http://127.0.0.1:8787
```

`sentinel snapshot` reads the chain through the official SDK's runtime read API
(`Client.read`), which is one `state_call` per subnet — the whole fleet (metagraph + weight
matrix for 138 subnets, ~35k neurons) lands in about 14 seconds.

### Tests

```bash
pip install pytest && pytest -q      # 19 tests over the metric and rule layer
```

The analysis layer is pure functions over chain-shaped dicts, so it is tested without a network
connection: Gini and HHI against textbook values, u16 scaling of consensus, stale-validator
counts, weight-mirroring clustering, every rule's trigger and severity ordering.

---

## Architecture

```
        finney (wss)                          collector cron (every 30 min)
             │                                          │
   sentinel/chain.py  ── reads ──► sentinel/collect.py ──┤
   endpoint fallback,            metrics · rules ·      │
   retries, concurrency          history roll-forward   │
                                                         ▼
                                          data branch (single commit, force-pushed)
                                          overview.json · anomalies.json · subnets/*.json
                                                         │
                        ┌────────────────────────────────┴───────────────┐
                        ▼                                                ▼
        Cloudflare Worker  /api/* → raw branch, edge-cached    GitHub Pages (docs/) mirror
        + the dashboard itself                                  + demo video
```

- `sentinel/` — chain access, metrics, rules, history, CLI, dev server.
- `site/` — the dashboard: one HTML file, one stylesheet, one ES module. No framework, no build step.
- `worker/` — an edge worker that serves the same site and proxies the snapshot with a 120 s edge cache.
- `deploy/snapshot.workflow.yml` — the CI definition (tests, collect, publish with one force-pushed commit). Drop it into `.github/workflows/` and the repo refreshes itself; the publish token used at upload time lacked the `workflow` scope, so it ships one directory over.
- `docs/` — GitHub Pages root: the same dashboard reading the data branch, the demo video, screenshots, and the technical write-ups.

### Data model

`overview.json` (~230 KB) holds one compact row per subnet plus the network roll-up.
`subnets/{netuid}.json` (~10 KB) holds everything for one subnet: metrics, score components,
findings, validator table, miner table, weight clusters and a 144-point history series that the
collector rolls forward from the previous snapshot. The dashboard fetches detail files on demand,
so a slow connection still gets the fleet table fast.

---

## Deployment

```bash
# snapshot (or let the scheduled workflow do it)
sentinel snapshot --out data --previous data

# edge worker: site + /api proxy
python3 scripts/build_worker.py
CF_WORKERS_TOKEN=... python3 scripts/deploy_worker.py

# GitHub Pages mirror (docs/)
python3 scripts/build_pages.py && git commit -am "docs" && git push
```

`data/config.json` (served with the site) decides where the page reads its snapshot:
`/api/` on the worker, the raw `data` branch on GitHub Pages, `./data/` when you run
`sentinel serve` locally.

---

## Honesty notes

- **Snapshot cadence, not streaming.** The dashboard is rebuilt every 30 minutes from chain
  state; only the block-height ticker is live. `sentinel watch` is the live path for a single
  subnet, and the JSON API is what a streaming UI would poll. The header says how far behind the
  snapshot is, instead of implying real time.
- **Consensus is reported as the chain reports it.** On subnets where Yuma has not run this
  epoch, consensus reads 0 across the validator set; that is shown as `consensus_absent` rather
  than smoothed away.
- **No synthetic data anywhere.** Nothing is back-filled, interpolated or modelled. If a subnet
  disappeared between snapshots it disappears from the table, and history stops growing.
- **Weight mirroring is an observation, not an accusation.** Identical weight rows can come from
  copying or from a shared open-source scoring implementation; the finding states the similarity
  and the cluster, and the reader decides which it is.
- **Not investment advice.** Prices are the subnets' own AMM spot and the on-chain TAO/USD feed.

## Hackathon disclosure

Subnet Sentinel was written for the 2026 Bittensor Global Hackathon during the hackathon window
(27 Nov 2026 – 12 Jan 2027); it is not a pre-existing project. Chain reads use the official
`bittensor` Python SDK; the dashboard, worker, collector, rule engine and tests were written for
this submission.

## License

MIT — see [LICENSE](LICENSE).

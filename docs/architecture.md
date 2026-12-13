# Architecture

Subnet Sentinel is three small pieces: a collector that reads Subtensor, a pure
analysis layer, and a static page plus an edge worker that serve it. Nothing holds
state except one JSON snapshot branch, and nothing in the analysis layer needs a
network connection to be tested.

```
finney (wss)                     cron (every 30 min)              readers
     │                                   │
     ▼                                   ▼
sentinel/chain.py ──► sentinel/collect.py ──► data branch ──► Worker /api ──► dashboard
   endpoint fallback        metrics, rules,      (one commit)      edge cache    CLI
   retries, concurrency     history roll-forward
```

## 1. Reading the chain (`sentinel/chain.py`)

The Bittensor SDK exposes a runtime read API (`Client.read`) that answers one
question per `state_call`. Building a full `Metagraph` object instead costs about
ten times more per subnet, which matters when the sweep is 138 subnets.

* **Endpoint fallback** — `entrypoint-finney.opentensor.ai`, then OnFinality, then
  `lite.sub.latent.to`; the first that connects wins.
* **Retries** — each read is attempted up to three times with exponential backoff
  and a reconnect between attempts.
* **Concurrency** — a semaphore caps in-flight reads (12 by default). One flaky
  subnet returns its exception instead of emptying the snapshot.

Measured on the live network: 138 metagraphs in ~3 s, 138 weight matrices in ~8 s,
whole snapshot ~14 s.

## 2. Analysis (`sentinel/metrics.py`, `sentinel/anomalies.py`)

Pure functions over chain-shaped dicts — no I/O, no global state, no clock:

| Function | What it computes |
| --- | --- |
| `subnet_metrics()` | 40+ fields per subnet: participation, validator concentration (normalised HHI), stale validators, consensus (u16 → ratio), emission values, spot price, EMA gap, stake, burn, registration knobs |
| `health()` | 0–100 score from five components with fixed weights, plus the components themselves |
| `weight_mirroring()` | validator weight rows → cosine similarity → union-find clusters at ≥ 0.995 |
| `append_series()` | rolls a subnet's history forward one point (144 points kept) |
| `detect()` | 13 rules producing named findings with evidence and severity |

Units are explicit: `rao = 1e9` for TAO/alpha, `u16 = 65535` for consensus and
incentives, `I32F32` (`2^32`) for the moving price. Getting these wrong is the
easiest way to publish a dashboard that is confidently wrong, so each one has a
test.

## 3. Snapshot format

```
data/overview.json           one row per subnet + network roll-up + context  (~230 KB)
data/anomalies.json          the whole finding feed, severity-sorted            (~200 KB)
data/subnets/{netuid}.json   everything for one subnet, incl. 144-point series  (~10 KB)
data/run.json                what the last collector run did
```

The dashboard loads `overview.json` first (fast first paint), then fetches a
subnet file only when a row is opened. History lives inside the subnet file, so a
new snapshot never rewrites more than it needs.

The `data` branch is force-pushed with exactly one commit per run. A month of
30-minute snapshots is ~48 MB of objects that GitHub garbage-collects, instead of
a history that grows forever.

## 4. Serving

* **Cloudflare Worker** (`worker/src/worker.js`) — the site is inlined at build
  time (`scripts/build_worker.py`), and `/api/*` proxies the data branch with a
  120 s edge cache and a 60 s browser cache. Unknown paths fall through to
  `index.html`.
* **GitHub Pages** (`docs/`) — the same files, with `config.json` pointing at the
  raw `data` branch; also hosts the demo video and this document.
* **Local** — `sentinel serve --data data` serves the site and the snapshot on
  `127.0.0.1:8787`.

The client needs to know only one thing: where its JSON lives.
`site/config.json` — `{"data": "/api/"}` on the worker, the raw branch URL on
Pages, `./data/` in local development. No build step, no bundler, no framework.

## 5. Live block height

The header opens a WebSocket to `entrypoint-finney.opentensor.ai`, sends one
`chain_getHeader`, prints the block number, closes, and reconnects with backoff
(bounded to 25 s per connection). The snapshot age sits next to it, so the page
can be honest about which numbers are live (the block) and which are a 30-minute
snapshot (everything else).

## 6. Failure behaviour

* A subnet that fails to read is skipped and logged; the snapshot is still
  published, and the missing subnet simply disappears from the table.
* A worker whose upstream is down returns 503 with the upstream URL rather than a
  stale 200, so the page shows "snapshot unavailable" instead of pretending.
* The collector never writes a partial file: each JSON is written to `.tmp` and
  atomically renamed.

## 7. Testing

19 unit tests cover the parts that decide whether the page is right:

* Gini and normalised HHI against textbook values.
* u16 scaling of consensus, stake-weighted consensus.
* Stale-validator counting against a real cutoff.
* Price/emission arithmetic for a synthetic subnet.
* Weight-mirroring clustering, and that rows below `min_targets` are ignored.
* Every rule's trigger, its severity, and that every finding carries evidence.
* History roll-forward bounds.

`pytest -q` runs in under a second, without a chain connection, which is why the
GitHub Actions workflow can run the tests before every publish.

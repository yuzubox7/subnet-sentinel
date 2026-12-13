# Subnet Sentinel — pitch

**Track 2: Bittensor Developer Tools & Infrastructure** · 2026 Bittensor Global Hackathon

## The problem

Bittensor's 138 subnets are 138 separate incentive markets. Each one has its own
tempo, registration price, validator set and scoring behaviour, and each one can
degrade without anyone noticing: miners stop signalling, one validator absorbs
the stake, validators start publishing each other's weights, the epoch stops
stepping, the registration market pins at its ceiling.

The data to see this is public, but it is not *usable*. The existing views are
tables of raw chain fields — authoritative and unread. Nothing answers the question
an operator actually has at 3 a.m.: **which subnet is unhealthy right now, and
what exactly is wrong with it?**

## The product

Subnet Sentinel scores every subnet 0–100 from five chain readings whose weights
are printed on the page, ranks 13 rule-based findings with the numbers that
triggered them, and gives each subnet a page you can act on: validators by stake
with refresh lag, miners by emission, weight-mirroring clusters by UID, and a
144-point history.

Three things make it different from a dashboard:

1. **The score is auditable.** Five components with fixed weights, each shown
   per subnet. Anyone can recompute it by hand and argue with a specific number.
2. **The findings are claims, not charts.** `weight_mirroring`, `validator_monopoly`,
   `epoch_stall`, `consensus_absent`, `price_dislocation` — each carries evidence
   (`{largest_cluster: 14, mirrored_validators: 14, validators_measured: 14}`).
3. **The same engine is a CLI and an API.** `sentinel show 64`, `sentinel watch 64`
   and `GET /api/subnets/64.json` return what the page shows, so an operator can
   wire it into alerting instead of watching a browser.

### Who it is for

* **Subnet owners** — is my subnet actually being scored, and is my validator set
  independent?
* **Validators** — how does my stake/consensus compare, who is copying whom?
* **Delegators and analysts** — where is emission concentrated, which subnets are
  worth staking into, which are drifting?
* **Hackathon and ecosystem tooling** — a JSON feed of network health for other
  dashboards and bots.

## Why Bittensor needs this on-chain

The signals only exist on chain: weight matrices, validator permits, per-UID
emission, epoch state, subnet AMM reserves. A centralized indexer could serve them
too — and would then be the only party able to decide what "healthy" means.
Subnet Sentinel recomputes everything from `finney` on each run and publishes the
snapshot and the code that produced it, so the definition of healthy is inspectable
and forkable. The chain is also the only place the *interesting* anomaly lives:
near-identical weight rows are visible nowhere else.

## Technical execution

* Python collector over the Bittensor SDK's runtime read API: 138 metagraphs +
  138 weight matrices in ~14 s, endpoint fallback, retries, bounded concurrency.
* Pure metrics and rule layer, 19 unit tests, no network needed.
* Static dashboard (no framework, no build step) + Cloudflare Worker with edge
  caching, and a GitHub Pages mirror.
* Live block height over WebSocket, with the snapshot age always displayed.
* Public, MIT-licensed, with an architecture write-up and a 2:39 demo.

## Interoperability and extensibility

* **Reads** through the official SDK, so a runtime upgrade is the SDK's problem,
  not ours.
* **Writes** only JSON: `overview.json`, `anomalies.json`, `subnets/{netuid}.json`.
  Any other tool — Grafana, a Telegram bot, a notebook — can consume them.
* **Rules are data-shaped functions**, so adding a rule is one function plus one
  test; severities and codes are stable for alert routing.
* **The CLI is the same code path** as the page, so anything the product can show,
  a script can fetch.

## Go-to-market

1. **Free and open (now).** The dashboard and JSON feed stay free; the cost of
   running it is one Worker and a 30-minute collector job.
2. **Alerting as the paid surface (next).** A hosted "watch list" — subnets you
   care about, webhook/Telegram delivery on a new high-severity finding, with
   history and a per-rule threshold editor. This is what subnet owners and
   validators already pay for elsewhere (custom scripts, on-call time).
3. **Distribution.** Bittensor Discord subnet channels, the subnet-owner Telegram
   groups, and a weekly "network health" post generated from the same snapshot —
   each post links to the subnet page it summarizes. Every subnet page is a
   shareable artifact.
4. **Partnerships.** Subnet incubators (e.g. Bitstarter) get a pre-launch health
   score for the subnets they advise; validators get a public "independence" card.

**Roadmap:** rule thresholds configurable per subnet → alerting and history →
weight-matrix anomaly detail (per-validator divergence from the stake-weighted
consensus) → a hosted API with SLAs.

## Honest limits

The dashboard is a 30-minute snapshot; only the block height is live, and the page
says so. Consensus is reported as the chain reports it, including zeros. Weight
mirroring is an observation, not an accusation: identical rows can come from
copying or from a shared scoring implementation, and the finding says which
numbers make it true.

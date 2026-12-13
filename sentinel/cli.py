"""`sentinel` command line: snapshot, inspect, watch, serve."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .collect import run as run_snapshot

app = typer.Typer(add_completion=False, help="Subnet Sentinel - Bittensor subnet health, emission and anomaly monitor.")
console = Console()

SEV_STYLE = {"critical": "bold red", "high": "red", "medium": "yellow", "low": "cyan", "info": "dim"}


def _load(data: Path) -> dict:
    path = Path(data) / "overview.json"
    if not path.exists():
        console.print(f"[red]No snapshot at {path}[/red] - run [bold]sentinel snapshot[/bold] first.")
        raise typer.Exit(1)
    with path.open() as fh:
        return json.load(fh)


def _detail(data: Path, netuid: int) -> dict:
    path = Path(data) / "subnets" / f"{netuid}.json"
    if not path.exists():
        console.print(f"[red]No detail file for netuid {netuid}[/red]")
        raise typer.Exit(1)
    with path.open() as fh:
        return json.load(fh)


@app.command()
def snapshot(
    out: Path = typer.Option(Path("data"), help="Output directory."),
    previous: Optional[Path] = typer.Option(None, help="Previous snapshot directory (keeps history)."),
    netuids: Optional[str] = typer.Option(None, help="Comma-separated netuids (default: all)."),
    endpoint: Optional[str] = typer.Option(None, help="Subtensor websocket endpoint."),
) -> None:
    """Collect one snapshot from chain and write JSON."""
    ids = [int(x) for x in netuids.split(",")] if netuids else None
    overview = run_snapshot(
        out,
        previous,
        netuids=ids,
        endpoints=[endpoint] if endpoint else None,
    )
    n = overview["network"]
    console.print(
        f"[green]Snapshot written[/green] block {overview['block']} · {n['subnets']} subnets · "
        f"{n['active_uids']} active UIDs · {sum(n['anomalies'].values())} findings · "
        f"{overview['collect_seconds']}s"
    )


@app.command("ls")
def list_subnets(
    data: Path = typer.Option(Path("data")),
    sort: str = typer.Option("score", help="score|emission|stake|active|anomalies|netuid"),
    limit: int = typer.Option(25),
    ascending: bool = typer.Option(False),
) -> None:
    """Rank subnets by health, emission or anomalies."""
    ov = _load(data)
    keys = {
        "score": lambda s: s["score"],
        "emission": lambda s: s["emission_usd_day"],
        "stake": lambda s: s["stake_usd"],
        "active": lambda s: s["active_share"],
        "anomalies": lambda s: s["anomalies"],
        "netuid": lambda s: s["netuid"],
    }
    if sort not in keys:
        raise typer.BadParameter(f"sort must be one of {', '.join(keys)}")
    rows = sorted(ov["subnets"], key=keys[sort], reverse=not ascending)[:limit]

    table = Table(title=f"Subnet Sentinel · block {ov['block']} · {ov['generated_at']}", title_justify="left")
    for col, justify in (
        ("net", "right"),
        ("name", "left"),
        ("score", "right"),
        ("grade", "center"),
        ("active", "right"),
        ("vals", "right"),
        ("cons", "right"),
        ("emission $/d", "right"),
        ("findings", "right"),
    ):
        table.add_column(col, justify=justify)  # type: ignore[arg-type]

    for s in rows:
        table.add_row(
            str(s["netuid"]),
            s["name"][:22],
            f"{s['score']:.1f}",
            s["grade"],
            f"{s['active_uids']}/{s['num_uids']}",
            str(s["validators"]),
            f"{s['consensus_weighted']:.3f}",
            f"{s['emission_usd_day']:,.0f}",
            str(s["anomalies"]),
        )
    console.print(table)


@app.command()
def show(netuid: int, data: Path = typer.Option(Path("data"))) -> None:
    """Full detail for one subnet."""
    d = _detail(data, netuid)
    h = d["health"]
    console.print(f"[bold]{d['name']}[/bold]  netuid {netuid}  {d['state']}  score [bold]{h['score']}[/bold] ({h['grade']})")
    comps = " · ".join(f"{k} {v}" for k, v in h["components"].items())
    console.print(f"  {comps}")
    console.print(
        f"  UIDs {d['active_uids']}/{d['num_uids']} active · validators {d['validators']} · "
        f"consensus {d['consensus_weighted']:.3f} · stake ${d['stake_usd']:,.0f} · "
        f"emission ${d['emission_usd_day']:,.0f}/day"
    )
    console.print(
        f"  price {d['price_tao']:.6f} TAO (EMA {d['price_ema_tao']:.6f}) · burn {d['burn_tao']:.6f} TAO · "
        f"tempo {d['tempo']} · last step {d['blocks_since_last_step']} blocks ago"
    )
    if d["anomalies"]:
        console.print("\n[bold]Findings[/bold]")
        for f in d["anomalies"]:
            style = SEV_STYLE.get(f["severity"], "")
            console.print(f"  [{style}]{f['severity']:<7}[/{style}] {f['title']} - {f['detail']}")

    if d["validators_detail"]:
        t = Table(title="Validators (by stake)", title_justify="left")
        for col in ("uid", "stake (alpha)", "share", "consensus", "dividends", "active"):
            t.add_column(col)
        for v in d["validators_detail"][:15]:
            t.add_row(
                str(v["uid"]),
                f"{v['stake_alpha']:,.2f}",
                f"{v['stake_share'] * 100:.1f}%",
                f"{v['consensus']:.3f}",
                f"{v['dividends']:.3f}",
                "yes" if v["active"] else "no",
            )
        console.print(t)


@app.command()
def anomalies(
    data: Path = typer.Option(Path("data")),
    severity: Optional[str] = typer.Option(None, help="critical|high|medium|low"),
    limit: int = typer.Option(30),
) -> None:
    """The network-wide finding feed."""
    ov = _load(data)
    path = Path(data) / "anomalies.json"
    items = json.loads(path.read_text())["items"] if path.exists() else []
    if severity:
        items = [f for f in items if f["severity"] == severity]
    for f in items[:limit]:
        style = SEV_STYLE.get(f["severity"], "")
        console.print(
            f"[{style}]{f['severity']:<7}[/{style}] net {f['netuid']:>3} {f['name'][:18]:18} {f['title']} - {f['detail']}"
        )
    console.print(f"\n[dim]{len(items)} findings · block {ov['block']} · {ov['generated_at']}[/dim]")


@app.command()
def watch(
    netuid: int,
    interval: int = typer.Option(30, help="Seconds between reads."),
    data: Path = typer.Option(Path("data"), help="Snapshot directory whose network context the score uses."),
    endpoint: Optional[str] = typer.Option(None),
) -> None:
    """Poll one subnet live from chain and print what changed."""
    from .chain import Chain
    from .metrics import health, subnet_metrics, weight_mirroring

    # Use the same network-relative reference points the snapshot used, so a
    # score printed here matches the score on the page for the same block.
    context = {"active_share_p75": 0.05, "earners_share_p75": 0.2}
    overview = Path(data) / "overview.json"
    if overview.exists():
        try:
            context.update(json.loads(overview.read_text()).get("context") or {})
        except Exception:
            pass

    async def loop() -> None:
        chain = Chain(endpoints=[endpoint] if endpoint else None)
        await chain.connect()
        console.print(f"[dim]connected {chain.endpoint} - ctrl-c to stop[/dim]")
        last = None
        try:
            while True:
                m = await chain.read("metagraph", netuid=netuid)
                price = float((await chain.read("alpha_price", netuid=netuid))["tao_per_alpha"])
                usd = float((await chain.read("tao_usd_price"))["accepted_usd"])
                metrics = subnet_metrics(m, spot_price=price, tao_usd=usd)
                h = health(metrics, context)
                stamp = time.strftime("%H:%M:%S")
                line = (
                    f"[{stamp}] block {m['block']} · score {h['score']:.1f} · "
                    f"active {metrics['active_uids']}/{metrics['num_uids']} · "
                    f"validators {metrics['validators']} · consensus {metrics['consensus_weighted']:.3f} · "
                    f"price {price:.6f}"
                )
                if last:
                    delta = h["score"] - last["score"]
                    if abs(delta) >= 0.1 or metrics["active_uids"] != last["active_uids"]:
                        line += f"  [yellow]Δ score {delta:+.1f} · Δ active {metrics['active_uids'] - last['active_uids']:+d}[/yellow]"
                console.print(line)
                last = {"score": h["score"], "active_uids": metrics["active_uids"]}
                await asyncio.sleep(interval)
        finally:
            await chain.close()

    try:
        asyncio.run(loop())
    except KeyboardInterrupt:
        pass


@app.command()
def serve(
    data: Path = typer.Option(Path("data"), help="Snapshot directory pulled by the page."),
    port: int = typer.Option(8787),
    site: Path = typer.Option(Path("site"), help="Static site directory."),
) -> None:
    """Serve the dashboard locally against a snapshot directory."""
    from .server import serve as _serve

    _serve(site, data, port)


@app.command()
def version() -> None:
    console.print(f"subnet-sentinel {__version__}")


if __name__ == "__main__":
    app()

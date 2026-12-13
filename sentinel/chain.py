"""Thin async wrapper around the Bittensor SDK with endpoint fallback and retries.

The SDK's ``Client.read()`` path hits the runtime's read API directly (one
``state_call`` per subnet), which is roughly ten times cheaper than building a
full ``Metagraph`` object — that difference is what makes a 138-subnet sweep in
a few seconds possible.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Iterable, Sequence

log = logging.getLogger("sentinel.chain")

DEFAULT_ENDPOINTS: tuple[str, ...] = (
    "wss://entrypoint-finney.opentensor.ai:443",
    "wss://bittensor-finney.api.onfinality.io/public-ws",
    "wss://lite.sub.latent.to:443",
)


class ChainError(RuntimeError):
    pass


class Chain:
    """A reconnecting read-only handle on a Subtensor network."""

    def __init__(
        self,
        network: str = "finney",
        endpoints: Sequence[str] | None = None,
        concurrency: int = 12,
        attempts: int = 3,
    ) -> None:
        self.network = network
        self.endpoints = tuple(endpoints or DEFAULT_ENDPOINTS)
        self.concurrency = concurrency
        self.attempts = attempts
        self._client: Any = None
        self._connect_lock = asyncio.Lock()
        self._sem = asyncio.Semaphore(concurrency)
        self.endpoint: str | None = None

    # ---- lifecycle ---------------------------------------------------
    async def connect(self) -> "Chain":
        async with self._connect_lock:
            if self._client is not None:
                return self
            from bittensor.client import Client

            last: Exception | None = None
            for url in self.endpoints:
                try:
                    client = Client(network=url)
                    await client.connect()
                    self._client = client
                    self.endpoint = url
                    log.info("connected to %s", url)
                    return self
                except Exception as exc:  # pragma: no cover - network dependent
                    last = exc
                    log.warning("endpoint %s failed: %s", url, exc)
            raise ChainError(f"could not connect to any endpoint: {last}")

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.close()
            except Exception:  # pragma: no cover
                pass

    async def __aenter__(self) -> "Chain":
        return await self.connect()

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # ---- reads -------------------------------------------------------
    async def read(self, item: str, **params: Any) -> Any:
        """One read, retried, with a reconnect between attempts."""
        delay = 0.6
        last: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                if self._client is None:
                    await self.connect()
                async with self._sem:
                    return await self._client.read(item, **params)
            except Exception as exc:
                last = exc
                log.debug("read %s%s failed (attempt %s): %s", item, params, attempt, exc)
                if attempt < self.attempts:
                    await asyncio.sleep(delay)
                    delay *= 2
                    await self.close()
        raise ChainError(f"read {item}{params} failed: {last}")

    async def read_many(
        self, item: str, param_name: str, values: Iterable[int | str]
    ) -> dict[int | str, Any]:
        """Read one item across many params concurrently.

        Failures come back as the exception object for that key instead of
        aborting the sweep, so one flaky subnet cannot empty a whole snapshot.
        """

        async def one(v: int | str):
            try:
                return v, await self.read(item, **{param_name: v})
            except Exception as exc:  # pragma: no cover - network dependent
                log.warning("read %s(%s) failed: %s", item, v, exc)
                return v, exc

        pairs = await asyncio.gather(*(one(v) for v in values))
        return dict(pairs)

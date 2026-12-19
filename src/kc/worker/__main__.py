"""Worker entrypoint: `python -m src.kc.worker` (Cloud Run Job drain) or `--daemon` (persistent VM worker)."""
import argparse
import asyncio
import logging
import signal
import socket
import sys

from src.kc.core.config import settings
from src.kc.core.db import build_asyncpg_engine_args, engine
from src.kc.modules.ingestion.parsers.parse import (
    BACKGROUND_JOB_TYPES,
    INGEST_JOB_TYPES,
    is_transaction_pooler_url,
    notify_job_enqueued,
    reap,
    register_lane_wakeup,
    unregister_lane_wakeup,
)
from src.kc.modules.research.checkpoint import close_checkpointer, setup_checkpointer
from src.kc.worker.runner import run_worker

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def _is_transaction_pooler(database_url: str) -> bool:
    return is_transaction_pooler_url(database_url)


async def _listen_for_job_notifications(stop: asyncio.Event) -> None:
    if _is_transaction_pooler(settings.database_url):
        logger.info("Skipping Postgres LISTEN (transaction pooler detected); using adaptive polling.")
        return

    import asyncpg

    url, connect_args = build_asyncpg_engine_args(settings.database_url)
    pg_dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    ssl_arg = connect_args.get("ssl")
    while not stop.is_set():
        conn = None
        try:
            conn = (
                await asyncpg.connect(pg_dsn, ssl=ssl_arg)
                if ssl_arg is not None
                else await asyncpg.connect(pg_dsn)
            )

            def _on_notify(_c, _pid, _channel, payload):
                job_type = "ingest" if str(payload).strip() == "ingest" else "graph_sync"
                notify_job_enqueued(job_type)

            await conn.add_listener("kc_jobs", _on_notify)
            logger.info("Postgres LISTEN kc_jobs active for instant worker wakeup.")
            await stop.wait()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Postgres LISTEN kc_jobs disconnected (%s); retrying in 10s", exc)
            try:
                await asyncio.wait_for(stop.wait(), timeout=10.0)
            except TimeoutError:
                pass
        finally:
            if conn is not None:
                try:
                    await conn.close()
                except Exception as close_exc:  # noqa: BLE001
                    logger.debug("Ignoring LISTEN connection close error: %s", close_exc)


async def main(daemon: bool = False):
    stop = asyncio.Event()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    except NotImplementedError:
        pass

    await setup_checkpointer()
    await reap()
    host = socket.gethostname()
    if not daemon:
        try:
            await asyncio.gather(
                *(
                    run_worker(f"{host}-{i}", exit_when_empty=True, stop=stop)
                    for i in range(settings.worker_concurrency)
                )
            )
        finally:
            await close_checkpointer()
            await engine.dispose()
        return

    ingest_ev = asyncio.Event()
    bg_ev = asyncio.Event()
    register_lane_wakeup("ingest", ingest_ev)
    register_lane_wakeup("background", bg_ev)
    try:
        coros = [
            *(
                run_worker(
                    f"{host}-ingest-{i}",
                    exit_when_empty=False,
                    stop=stop,
                    job_types=INGEST_JOB_TYPES,
                    wakeup_event=ingest_ev,
                    warm_embedder_on_start=True,
                )
                for i in range(max(1, settings.ingest_worker_concurrency))
            ),
            *(
                run_worker(
                    f"{host}-bg-{i}",
                    exit_when_empty=False,
                    stop=stop,
                    job_types=BACKGROUND_JOB_TYPES,
                    wakeup_event=bg_ev,
                )
                for i in range(max(1, settings.worker_concurrency))
            ),
            _listen_for_job_notifications(stop),
        ]
        await asyncio.gather(*coros)
    finally:
        unregister_lane_wakeup("ingest", ingest_ev)
        unregister_lane_wakeup("background", bg_ev)
        await close_checkpointer()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Knowledge Cartographer background job worker.")
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Run persistently with priority lanes and Postgres LISTEN/NOTIFY (for VM deployments).",
    )
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.run(main(daemon=args.daemon), loop_factory=asyncio.SelectorEventLoop)
    else:
        asyncio.run(main(daemon=args.daemon))

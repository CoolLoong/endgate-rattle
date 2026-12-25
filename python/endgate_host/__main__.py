from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys

from .runtime import PluginHostRuntime

BACKOFF_STEPS = (0.5, 1.0, 2.0, 5.0)
DEFAULT_PLUGIN_SOCKET = "endgate-control.sock"


async def _wait_for_socket(socket_path: str, timeout: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if Path(socket_path).exists():
            return
        await asyncio.sleep(0.05)
    raise TimeoutError(f"timed out waiting for control socket {socket_path}")


async def _run_host_loop(
    socket_path: str,
    secret_bytes: bytes | None,
    plugins_dir: str,
    managed: bool,
    client_id: str,
    stop_event: asyncio.Event,
    proxy_proc: subprocess.Popen[bytes] | None = None,
) -> None:
    logger = logging.getLogger("endgate.host")
    attempt = 0
    while not stop_event.is_set():
        if proxy_proc is not None and proxy_proc.poll() is not None:
            break
        runtime = PluginHostRuntime(
            secret_bytes, client_id=client_id, managed=managed, logger=logger
        )
        try:
            loaded = runtime.load_directory(plugins_dir)
            logger.info("loaded %d plugin(s) from %s", len(loaded), plugins_dir)
            await runtime.connect_unix(socket_path)
            logger.info("connected to proxy control socket %s", socket_path)
            attempt = 0
            done_task = asyncio.create_task(runtime.wait_done())
            stop_task = asyncio.create_task(stop_event.wait())
            _, pending = await asyncio.wait(
                {done_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for p in pending:
                p.cancel()
        except Exception as exc:
            logger.warning("plugin host connection failed: %s", exc)
        finally:
            await runtime.close()
        if stop_event.is_set():
            break
        if proxy_proc is not None and proxy_proc.poll() is not None:
            break
        delay = BACKOFF_STEPS[min(attempt, len(BACKOFF_STEPS) - 1)]
        attempt += 1
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except TimeoutError:
            pass


async def _main_async(args: argparse.Namespace) -> int:
    socket_path = args.socket or os.environ.get("ENDGATE_PLUGIN_SOCKET") or DEFAULT_PLUGIN_SOCKET
    plugins_dir = args.plugins or "plugins"

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    proxy_proc: subprocess.Popen[bytes] | None = None

    def _on_signal() -> None:
        stop_event.set()
        if proxy_proc is not None and proxy_proc.poll() is None:
            proxy_proc.terminate()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _on_signal)
        except NotImplementedError:
            pass

    if args.launch_proxy:
        token = os.urandom(32)
        env = dict(os.environ)
        env["ENDGATE_CONTROL_TOKEN"] = token.hex()
        cmd = [args.launch_proxy]
        if args.config:
            cmd.extend(["--config", args.config])
        proxy_proc = subprocess.Popen(cmd, env=env)
        try:
            await _wait_for_socket(socket_path, timeout=15.0)
            await _run_host_loop(
                socket_path=socket_path,
                secret_bytes=token,
                plugins_dir=plugins_dir,
                managed=True,
                client_id=args.client_id,
                stop_event=stop_event,
                proxy_proc=proxy_proc,
            )
        finally:
            if proxy_proc.poll() is None:
                proxy_proc.terminate()
                try:
                    proxy_proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proxy_proc.kill()
        return proxy_proc.returncode or 0

    token_env = os.environ.get("ENDGATE_CONTROL_TOKEN", "").strip()
    secret_bytes = bytes.fromhex(token_env) if len(token_env) == 64 else None

    await _run_host_loop(
        socket_path=socket_path,
        secret_bytes=secret_bytes,
        plugins_dir=plugins_dir,
        managed=not args.external,
        client_id=args.client_id,
        stop_event=stop_event,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m endgate_host")
    parser.add_argument("--config", default=None)
    parser.add_argument("--socket", default=None)
    parser.add_argument("--plugins", default=None)
    parser.add_argument("--client-id", default="endgate-python-host")
    parser.add_argument("--external", action="store_true")
    parser.add_argument("--launch-proxy", default=None)
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    sys.exit(main())

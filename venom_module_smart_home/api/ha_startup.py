from __future__ import annotations

import asyncio
import logging
import os
from contextlib import suppress
from pathlib import Path
from shutil import which

import httpx
from pydantic import BaseModel, field_validator

logger = logging.getLogger(__name__)
CONTAINER = "home-assistant"


class NativeHomeAssistantConfig(BaseModel):
    executable: Path
    config_dir: Path

    @field_validator("executable", "config_dir")
    @classmethod
    def absolute_path(cls, path: Path) -> Path:
        if not path.is_absolute():
            raise ValueError("Native Home Assistant requires absolute paths")
        return path


async def run_native_home_assistant(
    client: httpx.AsyncClient, config: NativeHomeAssistantConfig
) -> None:
    with suppress(httpx.RequestError):
        response = await client.get("", timeout=1.5)
        if response.status_code in {200, 401, 403}:
            return

    command = [str(config.executable), "--config", str(config.config_dir)]
    if setpriv := which("setpriv"):
        command[:0] = [setpriv, "--pdeathsig", "TERM"]
    command[:0] = ["/bin/sh", "-c", 'umask 077; exec "$@"', "sh"]

    # Components can use executables installed alongside hass in its own venv.
    env = {**os.environ, "PATH": os.pathsep.join((str(config.executable.parent), os.defpath))}
    try:
        with (config.config_dir / "home-assistant-launch.log").open("w") as launch_log:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=config.config_dir,
                env=env,
                stdout=launch_log,
                stderr=asyncio.subprocess.STDOUT,
            )
    except OSError:
        logger.warning("Smart Home could not launch native Home Assistant.", exc_info=True)
        return

    logger.info("Smart Home started native Home Assistant.")
    try:
        exit_code = await process.wait()
        logger.warning("Native Home Assistant exited with status %s.", exit_code)
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=10)
            except TimeoutError:
                logger.warning("Native Home Assistant did not exit after SIGTERM.")
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            except asyncio.CancelledError:
                # The host can cancel module cleanup while Recorder is flushing.
                await asyncio.wait_for(process.wait(), timeout=8)
                raise


async def _docker(*command: str, timeout: float = 8) -> tuple[bool, str]:
    process = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout)
        return process.returncode == 0, stdout.decode(errors="replace").strip()
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def _start_container() -> None:
    desktop = which("docker.exe")
    if desktop:
        docker = (desktop, "--context", "desktop-linux")
        ready = False
        with suppress(TimeoutError):
            ready, _ = await _docker(*docker, "info", "--format", "{{.ServerVersion}}")
        if not ready:
            started, _ = await _docker(desktop, "desktop", "start", "--timeout", "45", timeout=48)
            if not started:
                logger.warning("Smart Home could not start Docker Desktop.")
                return
    else:
        executable = which("docker")
        if executable is None:
            logger.warning("Smart Home could not find a local Docker client.")
            return
        docker = (executable, "--host", "unix:///var/run/docker.sock")

    found, running = await _docker(
        *docker, "container", "inspect", "--format", "{{.State.Running}}", CONTAINER
    )
    if not found:
        logger.warning("Smart Home could not find the %s container on local Docker.", CONTAINER)
        return
    if running == "true":
        return

    started, _ = await _docker(*docker, "container", "start", CONTAINER)
    if started:
        logger.info("Smart Home started the existing %s container.", CONTAINER)
    else:
        logger.warning("Smart Home could not start the %s container.", CONTAINER)


async def start_home_assistant(client: httpx.AsyncClient) -> None:
    try:
        await client.get("", timeout=1.5)
        return
    except httpx.RequestError:
        pass

    try:
        await _start_container()
    except (OSError, TimeoutError):
        logger.warning("Smart Home could not reach local Docker during startup.")

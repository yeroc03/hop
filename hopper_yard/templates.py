"""What hopper-yard writes when it makes something new: a new stack's file, and
a new hopper's service.

Both start as text in the layout of the owner's stacks (lists indented under
their key), so a new service looks like the ones written by hand beside it.
Values that might need quoting (paths, commands) are then set through
compose.py, which quotes them as YAML needs.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import blueprint
from .compose import ComposeFile
from .model import Hopper


@dataclass(frozen=True)
class Setup:
    """How new services are set up on this NAS."""
    hoppers_folder: str = "/volume1/docker/hopper"   # each hopper's data: <this>/<stack>/<hopper>/data
    image: str = "hopper:latest"
    web_image: str = "hopper-web:latest"
    env_file: str = "stack.env"     # PUID, PGID, TZ and the stack's secrets, beside the compose file
    web_port: int = 8380            # the web UI's port on the NAS: one per stack


DEFAULT_SETUP = Setup()


def data_folder(setup: Setup, stack_name: str, hopper_name: str) -> str:
    """Where a hopper keeps its database and logs, on the NAS."""
    return f"{setup.hoppers_folder}/{stack_name}/{hopper_name}/data"


def new_stack_text(name: str, setup: Setup = DEFAULT_SETUP) -> str:
    """A new stack's compose file: its name, and the group's web UI."""
    folder = f"{setup.hoppers_folder}/{name}"
    return f"""\
name: {name}

services:
  web-ui:
    image: {setup.web_image}
    container_name: hopper-{name}-web-ui
    restart: unless-stopped        # no init: it handles docker stop itself
    command: ["--root", {json.dumps(folder)}]
    env_file: {setup.env_file}            # it only reads PUID, PGID and TZ
    ports: ["{setup.web_port}:8380"]
    volumes:
      - {folder}:{folder}      # finds <hopper>/data/hopper.db inside
    read_only: true
    tmpfs: [/tmp]
    cap_drop: [ALL]
    cap_add: [SETUID, SETGID]      # to become PUID:PGID, then never again
    security_opt: ["no-new-privileges:true"]
"""


HOPPER_SERVICE = """\
{service}:
  image: {image}
  container_name: hopper-{name}
  restart: unless-stopped
  init: true
  stop_grace_period: 30s
  env_file:
    {env_file}
  environment:
    HOPPER_NAME: {name}
  volumes:
    - {socket}:{socket}
"""

# The order a new hopper's settings are written in, after HOPPER_NAME.
SETTING_ORDER = (blueprint.INPUT, blueprint.OUTPUT, blueprint.UNPROCESSED, blueprint.WORKSPACE,
                 blueprint.PROCESS_REPO, blueprint.PROCESS, blueprint.POSTPROCESS)


def add_hopper_service(compose: ComposeFile, hopper: Hopper, setup: Setup = DEFAULT_SETUP) -> None:
    """Add a new hopper's service to a compose file: the service around it
    (image, restart, the env file), its settings, and its mounts. Every hopper
    gets the Docker socket, as the owner's hoppers have now (hopper removes the
    tool containers it labelled through it)."""
    service = hopper.service or hopper.name
    compose.add_service(service, HOPPER_SERVICE.format(
        service=service, name=hopper.name, image=setup.image, env_file=setup.env_file,
        socket=blueprint.DOCKER_SOCKET))
    settings = hopper.settings()
    for setting in SETTING_ORDER:
        if settings[setting] is not None:
            compose.set_variable(service, setting, settings[setting])
    for mount in hopper.mounts:
        if mount.target != blueprint.DOCKER_SOCKET:
            compose.add_volume(service, f"{mount.source}:{mount.target}")

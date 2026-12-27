"""What a compose file gets when something in it is new: the file itself, a hopper's service, the stack's web UI.

Each is text in the layout of the owner's stacks (lists indented under their key), so a new service looks like the
ones written by hand beside it. A hopper's settings and shares are put in through compose.py, which quotes them as YAML
needs.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace

from . import blueprint
from .compose import ComposeFile, image_name


@dataclass(frozen=True)
class Setup:
    """How new services are set up on this NAS."""
    hoppers_folder: str = "/volume1/docker/hopper"   # each hopper's data: <this>/<stack>/<hopper>/data
    image: str = "hopper:latest"
    web_image: str = "hopper-stack:latest"
    env_file: str | list[str] = "stack.env"     # PUID, PGID, TZ and the stack's secrets, beside the compose file; or several
    web_port: int = 8380            # the web UI's port on the NAS: one per stack


DEFAULT_SETUP = Setup()


def with_registry(setup: Setup, registry: str) -> Setup:
    """The setup with new hoppers and web UIs pulled from a registry:
    "gitea.home.lan/hopper" -> image gitea.home.lan/hopper/hopper:latest and
    gitea.home.lan/hopper/hopper-stack:latest. Empty: the bare names, images
    built on this host. A scheme (http://) is dropped: Docker names have none."""
    prefix = registry.strip().split("://", 1)[-1].strip("/")
    if not prefix:
        return setup
    return replace(setup, image=f"{prefix}/{blueprint.HOPPER_IMAGE}:latest",
                   web_image=f"{prefix}/{blueprint.WEB_IMAGE}:latest")


def next_web_port(texts: list[str], first: int = DEFAULT_SETUP.web_port) -> int:
    """The first port from `first` on that no stack's web UI publishes on the
    NAS (each stack needs its own), given the stacks' compose files' text."""
    taken = set()
    for text in texts:
        try:
            compose = ComposeFile(text)
            services = [compose.service(name) for name in compose.service_names()]
        except Exception:                   # a file hopper-yard can't read takes no port
            continue
        for service in services:
            if not isinstance(service, dict) or not any(name in str(service.get("image") or "") for name in blueprint.WEB_IMAGES):
                continue
            for port in service.get("ports") or []:
                parts = str(port).split(":")
                if len(parts) >= 2 and parts[-2].isdigit():
                    taken.add(int(parts[-2]))
    port = first
    while port in taken:
        port += 1
    return port


def data_folder(setup: Setup, stack_name: str, hopper_name: str) -> str:
    """Where a hopper keeps its database and logs, on the NAS."""
    return f"{setup.hoppers_folder}/{stack_name}/{hopper_name}/data"


def new_file(name: str, made_from: str = "") -> str:
    """A new stack's compose file, with nothing in it yet."""
    says = f"# written by hop from {made_from}: from here on, this file is the stack\n" if made_from else ""
    return f"{says}name: {name}\n\nservices:\n"


def web_ui(name: str, setup: Setup = DEFAULT_SETUP) -> str:
    """The service of a stack's web UI, hopper-stack. It's a view of the stack and no part of it: the stack works
    without."""
    folder = f"{setup.hoppers_folder}/{name}"
    env_file = setup.env_file if isinstance(setup.env_file, str) else f"[{', '.join(setup.env_file)}]"
    return f"""\
web-ui:
  image: {setup.web_image}
  container_name: hopper-{name}-web-ui
  restart: unless-stopped        # no init: it handles docker stop itself
  command: ["--root", {json.dumps(folder)}]
  env_file: {env_file}            # it only reads PUID, PGID and TZ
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
  container_name: hopper-{stack}-{name}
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


def hopper(service: str, name: str, stack: str, setup: Setup = DEFAULT_SETUP) -> str:
    """A new hopper's service, but for its settings and its shares. Every hopper gets the Docker socket, as the
    owner's hoppers have now (hopper removes the tool containers it labelled through it). Its container is named
    hopper-<stack>-<name>, the stack a namespace (decided 2026-12-08, for looks: nothing finds a container by its name)."""
    env_file = setup.env_file if isinstance(setup.env_file, str) else "\n    ".join(f"- {file}" for file in setup.env_file)
    made = HOPPER_SERVICE.format(service=service, name=name, stack=stack, image=setup.image, env_file=env_file,
                                 socket=blueprint.DOCKER_SOCKET)
    return made + f"    - {data_folder(setup, stack, name)}:{blueprint.DATA_DIR}\n"


def usual(stack: str, name: str) -> dict[str, object]:
    """What hop writes in a hopper's service by itself, so that a .stack needn't say it."""
    return {"container_name": f"hopper-{stack}-{name}", "restart": "unless-stopped", "init": True, "stop_grace_period": "30s"}


def free_service(name: str, taken: list[str]) -> str:
    """A service for a hopper: its name, unless something else in the file is called that."""
    return name if name not in taken else next(f"{name}-{number}" for number in range(2, 1000) if f"{name}-{number}" not in taken)


def with_images(setup: Setup, said: dict[str, str]) -> Setup:
    """The setup with what a hopper's item says instead. The web UI's image is then from the registry its image is
    from. Its tag is its own: hopper-stack is versioned apart from hopper."""
    where, slash, last = said.get("image", "").rpartition("/")
    if image_name(last) == blueprint.HOPPER_IMAGE:
        said = {**said, "web_image": where + slash + setup.web_image.rpartition("/")[2]}
    return replace(setup, **said)

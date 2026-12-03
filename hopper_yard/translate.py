"""The translator: a compose file's text to a Stack, and a Stack back to text.

read_stack turns the text into a Stack. A service is a hopper when its
environment sets HOPPER_NAME, and the stack's web UI when it runs the
hopper-web image; anything else is kept as it is, untouched.

write_stack goes the other way by changing, in the text the Stack was read
from, only what differs: a setting hopper would now read differently, a
hopper added or removed, the stack's name. So a Stack nobody changed comes
back byte for byte, and one changed setting is one changed value in the file.
"""
from __future__ import annotations

from . import blueprint, templates
from .compose import ComposeFile, image_name
from .model import Hopper, Mount, Stack


def read_stack(text: str, file: str | None = None) -> Stack:
    """A Stack from a compose file's text."""
    compose = ComposeFile(text)
    stack = Stack(name=compose.name(), file=file, source=text)
    for service in compose.service_names():
        environment = compose.environment(service)
        if blueprint.NAME in environment:
            stack.hoppers.append(read_hopper(compose, service, environment))
        elif image_name(compose.image(service)) == blueprint.WEB_IMAGE and stack.web_ui is None:
            stack.web_ui = service
        else:
            stack.other_services.append(service)
    return stack


def read_hopper(compose: ComposeFile, service: str, environment: dict) -> Hopper:
    """One hopper from its service: its settings and its mounts."""
    def setting(name):
        value = environment.get(name)
        return value if value is not None and value.strip() else None   # blank is unset

    return Hopper(
        name=setting(blueprint.NAME),
        input=setting(blueprint.INPUT),
        output=setting(blueprint.OUTPUT),
        unprocessed=setting(blueprint.UNPROCESSED),
        workspace=setting(blueprint.WORKSPACE),
        process=setting(blueprint.PROCESS),
        process_repo=setting(blueprint.PROCESS_REPO),
        postprocess=setting(blueprint.POSTPROCESS),
        service=service,
        mounts=[Mount(source, target) for source, target in compose.volumes(service)],
    )


def write_stack(stack: Stack, setup: templates.Setup = templates.DEFAULT_SETUP) -> str:
    """The Stack's compose file: the text it was read from, with what changed changed."""
    compose = ComposeFile(stack.source)
    before = read_stack(stack.source)

    if stack.name is not None and stack.name != before.name:
        compose.set_name(stack.name)

    services_now = {hopper.service or hopper.name for hopper in stack.hoppers}
    for old in before.hoppers:
        if old.service not in services_now:
            compose.remove_service(old.service)

    old_by_service = {old.service: old for old in before.hoppers}
    for hopper in stack.hoppers:
        old = old_by_service.get(hopper.service)
        if old is None:
            templates.add_hopper_service(compose, hopper, setup)
            continue
        old_settings = old.settings()
        for setting, value in hopper.settings().items():
            if not blueprint.same_meaning(setting, old_settings[setting], value):
                compose.set_variable(hopper.service, setting, value)
    return compose.text()

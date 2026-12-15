"""Each microphone receives its owner's direction and the other host's name."""

from .recording import LISTENER, TELLER


def role_views(teller_base, spec):
    hosts = spec.hosts
    common = dict(output_language=teller_base["output_language"], studio_background=hosts.situation)
    if hosts.show_title is not None:
        common["show_title"] = hosts.show_title

    def brief(role, other):
        host = hosts.host(role)
        own = dict(name=host.display_name, character=host.character)
        if host.knowledge_boundary:
            own["knowledge_boundary"] = host.knowledge_boundary
        return dict(common, you=own, co_host=hosts.host(other).display_name)

    # The writer's assignment also contains directions for the whole cast.
    # The teller already has a personal brief; retain the rest of the assignment.
    teller = dict(teller_base, **brief("teller", "listener"))
    if "assignment" in teller:
        teller["assignment"] = {k: v for k, v in teller["assignment"].items() if k != "speakers"}
    return {TELLER: teller, LISTENER: brief("listener", "teller")}

from collections.abc import Callable, Mapping

from harness.shared import env_names

DOMAIN_MARK = "."


def named(environ: Mapping[str, str], host: Callable[[], str]) -> Mapping[str, str]:
    if environ.get(env_names.COMPUTERNAME):
        return environ
    return {**environ, env_names.COMPUTERNAME: host().partition(DOMAIN_MARK)[0]}

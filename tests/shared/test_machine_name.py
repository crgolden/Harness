from harness.shared import env_names, machine_name
from harness.testing import generated


def test_must_name_the_machine_by_its_host_name_without_the_domain() -> None:
    host, name = generated.lowercase_token(), generated.uppercase_token()
    environ = {name: generated.lowercase_token()}
    full = host + machine_name.DOMAIN_MARK + generated.host()
    assert machine_name.named(environ, lambda: full) == environ | {env_names.COMPUTERNAME: host}


def test_control_a_machine_the_environment_names_keeps_that_environment() -> None:
    environ = {env_names.COMPUTERNAME: generated.uppercase_token()}
    no_answers: list[str] = []
    assert machine_name.named(environ, no_answers.pop) is environ

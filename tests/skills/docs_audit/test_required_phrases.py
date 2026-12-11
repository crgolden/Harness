import json
import os

from harness.shared import exit_codes, json_fields, text_lines
from harness.skills.docs_audit import required_phrases
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles


def doc_name() -> str:
    return required_phrases.DOC_SEPARATOR.join((generated.repo_name(), generated.lowercase_token()))


def gates_root() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def config_path() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def doc_path(root: str, name: str) -> str:
    return os.path.join(root, *name.split(required_phrases.DOC_SEPARATOR))


def test_must_name_a_phrase_the_doc_no_longer_holds() -> None:
    root, name, kept, lost = gates_root(), doc_name(), generated.text(), generated.text()
    files = FakeFiles({doc_path(root, name): generated.text() + text_lines.LINE_END + kept + text_lines.LINE_END})
    missing = required_phrases.missing_phrases(root, {name: [kept, lost]}, files)
    assert missing == [required_phrases.PROBLEM.format(doc=name, phrase=lost)]


def test_must_name_a_doc_that_is_not_there() -> None:
    root, name = gates_root(), doc_name()
    missing = required_phrases.missing_phrases(root, {name: [generated.text()]}, FakeFiles())
    assert missing == [required_phrases.PROBLEM.format(doc=name, phrase=required_phrases.MISSING)]


def test_control_a_doc_holding_every_phrase_owes_nothing() -> None:
    root, name, phrases = gates_root(), doc_name(), [generated.text(), generated.text()]
    files = FakeFiles({doc_path(root, name): text_lines.LINE_END.join(phrases)})
    assert required_phrases.missing_phrases(root, {name: phrases}, files) == []


def test_control_a_config_naming_a_phrase_for_every_doc_has_no_problem() -> None:
    assert required_phrases.config_problems({doc_name(): [generated.text()]}) == []


def test_must_fail_a_config_naming_no_doc() -> None:
    assert required_phrases.config_problems({}) == [required_phrases.EMPTY_CONFIG]


def test_must_fail_a_doc_the_config_gives_no_phrase() -> None:
    bare = doc_name()
    problems = required_phrases.config_problems({bare: [], doc_name(): [generated.text()]})
    assert problems == [required_phrases.NO_PHRASES.format(doc=bare)]


def test_must_count_the_phrases_present_in_the_configured_docs() -> None:
    root, name, phrases, config = gates_root(), doc_name(), [generated.text()], config_path()
    configured = {name: phrases}
    files = FakeFiles({config: json.dumps(configured), doc_path(root, name): picks.first(phrases)})
    summary = required_phrases.SUMMARY.format(present=len(phrases), total=len(phrases), docs=len(configured))
    assert required_phrases.run(config, files, root) == (exit_codes.SUCCEEDED, [summary])


def test_must_read_a_configs_schema_key_as_no_doc() -> None:
    root, name, phrases, config = gates_root(), doc_name(), [generated.text()], config_path()
    configured = {name: phrases}
    held = {json_fields.SCHEMA_KEY: generated.text(), **configured}
    files = FakeFiles({config: json.dumps(held), doc_path(root, name): picks.first(phrases)})
    summary = required_phrases.SUMMARY.format(present=len(phrases), total=len(phrases), docs=len(configured))
    assert required_phrases.run(config, files, root) == (exit_codes.SUCCEEDED, [summary])


def test_must_fail_naming_each_missing_phrase_before_the_count() -> None:
    root, name, phrases, config = gates_root(), doc_name(), [generated.text()], config_path()
    configured, present = {name: phrases}, list[str]()
    files = FakeFiles({config: json.dumps(configured), doc_path(root, name): generated.text()})
    problem = required_phrases.PROBLEM.format(doc=name, phrase=picks.first(phrases))
    line = required_phrases.MISSING_LINE.format(line=problem)
    summary = required_phrases.SUMMARY.format(present=len(present), total=len(phrases), docs=len(configured))
    assert required_phrases.run(config, files, root) == (exit_codes.FAILED, [line, summary])


def test_must_fail_a_config_with_a_problem_and_read_no_doc() -> None:
    config = config_path()
    files = FakeFiles({config: json.dumps({})})
    assert required_phrases.run(config, files, gates_root()) == (exit_codes.FAILED, [required_phrases.EMPTY_CONFIG])


def test_must_fail_with_no_gates_checkout() -> None:
    config = config_path()
    files = FakeFiles({config: json.dumps({doc_name(): [generated.text()]})})
    assert required_phrases.run(config, files, None) == (exit_codes.FAILED, [required_phrases.NO_GATES_CHECKOUT])


def test_must_require_the_config_option_on_the_check_command() -> None:
    config = config_path()
    parsed = required_phrases.parser().parse_args([required_phrases.CHECK, required_phrases.CONFIG_OPTION, config])
    assert parsed.config == config

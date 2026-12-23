import json
from typing import Any

from harness.hooks import card_owed, goal_check, rejection_hold
from harness.shared import artifact_db_calls, messages, plain_words, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.skills.parking_lot import parking_lot
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


class Call:
    def __init__(self) -> None:
        self.id = word()
        self.name = word()
        self.input = {word(): word()}


def typed(said: str) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: said},
    }


def result(tool_id: str, said: str, error: bool = False) -> dict[str, Any]:
    block = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.CONTENT: said,
        protocol.IS_ERROR: error,
    }
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}}


def rejected(call: Call, feedback: str | None = None) -> dict[str, Any]:
    said = line(protocol.REJECTION_SENTENCE, word())
    if feedback is not None:
        said = line(said, protocol.REJECTION_SAID, feedback)
    return result(call.id, said, error=True)


def called(call: Call) -> dict[str, Any]:
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call.id,
        protocol.TOOL_NAME_FIELD: call.name,
        protocol.TOOL_INPUT_FIELD: call.input,
    }
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: [block]},
    }


def goal_reprompt() -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.USER,
        protocol.IS_META: True,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {
            protocol.ROLE: protocol.USER,
            protocol.CONTENT: protocol.STOP_FEEDBACK_PREFIX + "\n" + word(),
        },
    }


def goal_set() -> dict[str, Any]:
    attachment = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_SENTINEL: True, protocol.GOAL_CONDITION: word()}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


class Bench:
    def __init__(self, records: list[dict[str, Any]], lead: str | None = None) -> None:
        self.files = FakeFiles()
        self.path = transcript_fixtures.placed(self.files.temp)
        written = [json.dumps(record, separators=protocol.RECORD_SEPARATORS) for record in records]
        leading = [] if lead is None else [lead]
        text = text_lines.LINE_END.join([*leading, *written]) + text_lines.LINE_END
        transcript_fixtures.write_text(self.files, self.path, text)

    def evaluate(self, name: str, tool_input: dict[str, Any]) -> tuple[str, messages.Text | None]:
        return rejection_hold.evaluate(name, tool_input, self.path, held=fake_adapters(self.files))

    def scripts(self) -> list[str]:
        return rejection_hold.refused_scripts(self.path, adapters=fake_adapters(self.files))


def refused(records: list[dict[str, Any]], name: str, tool_input: dict[str, Any]) -> bool:
    verdict, _ = Bench(records).evaluate(name, tool_input)
    return verdict == rejection_hold.DENY


def again(call: Call, records: list[dict[str, Any]]) -> bool:
    return refused(records, call.name, call.input)


def script_call(script: str, words: str) -> Call:
    call = Call()
    call.input = {protocol.COMMAND: plain_words.SPACE.join((word(), folder(script), words))}
    return call


def refused_scripts(records: list[dict[str, Any]]) -> list[str]:
    return Bench(records).scripts()


def test_must_name_the_script_and_its_words_a_rejection_with_no_word_refused() -> None:
    script, words = word() + picks.first(rejection_hold.SCRIPT_SUFFIXES), word()
    call = script_call(script, words)
    assert refused_scripts([typed(word()), called(call), rejected(call)]) == [plain_words.SPACE.join((script, words))]


def test_must_name_a_rejected_landed_card_command_in_the_words_its_owed_line_quotes() -> None:
    repo = word()
    command = plain_words.SPACE.join(
        (word(), json.dumps(folder(word(), goal_check.PARKING_LOT_SCRIPT)), parking_lot.COMMITTED, repo)
    )
    owed = card_owed.LANDED_LINE.format(key=word(), repo=repo, checkout=folder(word()))
    script = rejection_hold.script_call({protocol.COMMAND: command})
    assert script is not None
    assert script in owed


def test_must_name_a_rejected_card_refresh_command_in_the_words_its_owed_line_quotes() -> None:
    repo, checkout = word(), folder(word())
    script_path = json.dumps(folder(word(), goal_check.PARKING_LOT_SCRIPT))
    message_file = json.dumps(folder(word(), word()))
    command = plain_words.SPACE.join(
        (word(), script_path, parking_lot.COMMIT, repo, message_file, parking_lot.CHECKOUT_OPTION, json.dumps(checkout))
    )
    owed = card_owed.REFRESH.format(repo=repo, checkout=checkout, key=word())
    script = rejection_hold.script_call({protocol.COMMAND: command})
    assert script is not None
    assert script in owed


def test_control_a_rejected_call_of_another_repo_is_not_in_the_refresh_line() -> None:
    script_path = json.dumps(folder(word(), goal_check.PARKING_LOT_SCRIPT))
    command = plain_words.SPACE.join((word(), script_path, parking_lot.COMMIT, word()))
    owed = card_owed.REFRESH.format(repo=word(), checkout=folder(word()), key=word())
    script = rejection_hold.script_call({protocol.COMMAND: command})
    assert script is not None
    assert script not in owed


def test_control_a_rejection_with_feedback_names_no_refused_script() -> None:
    call = script_call(word() + picks.first(rejection_hold.SCRIPT_SUFFIXES), word())
    assert refused_scripts([typed(word()), called(call), rejected(call, word())]) == []


def test_control_a_command_running_no_script_names_none() -> None:
    call = script_call(word(), word())
    assert refused_scripts([typed(word()), called(call), rejected(call)]) == []


def test_control_any_words_the_operator_writes_clear_the_refused_scripts() -> None:
    call = script_call(word() + picks.first(rejection_hold.SCRIPT_SUFFIXES), word())
    assert refused_scripts([typed(word()), called(call), rejected(call), typed(word())]) == []


def test_must_block_the_same_call_again_after_a_rejection_with_no_word() -> None:
    call = Call()
    assert again(call, [typed(word()), called(call), rejected(call)])


def test_must_still_block_the_same_call_across_a_goal_reprompt() -> None:
    call = Call()
    assert again(call, [typed(word()), called(call), rejected(call), goal_reprompt()])


def test_control_a_different_call_runs_after_a_rejection_with_no_word() -> None:
    call, other = Call(), Call()
    assert not again(other, [typed(word()), called(call), rejected(call)])


def test_must_block_the_same_command_under_a_new_description() -> None:
    call = Call()
    records = [typed(word()), called(call), rejected(call)]
    cosmetic = {name: word() for name in rejection_hold.COSMETIC_INPUTS}
    assert refused(records, call.name, {**call.input, **cosmetic})


def test_control_the_same_tool_with_a_changed_input_runs() -> None:
    call = Call()
    records = [typed(word()), called(call), rejected(call)]
    assert not refused(records, call.name, {word(): word()})


def test_control_any_words_the_operator_writes_lift_the_hold() -> None:
    call = Call()
    assert not again(call, [typed(word()), called(call), rejected(call), typed(word()), goal_reprompt()])


def test_control_a_goal_the_operator_sets_lifts_the_hold() -> None:
    call = Call()
    assert not again(call, [typed(word()), called(call), rejected(call), goal_set()])


def test_control_feedback_typed_with_the_rejection_holds_nothing() -> None:
    call = Call()
    assert not again(call, [typed(word()), called(call), rejected(call, word())])


def test_control_a_tool_result_quoting_the_rejection_sentence_holds_nothing() -> None:
    call = Call()
    quoted = result(call.id, line(word(), protocol.REJECTION_SENTENCE))
    assert not again(call, [typed(word()), called(call), quoted])


def test_control_a_hook_denial_is_no_rejection() -> None:
    call = Call()
    denied = result(call.id, goal_check.BLOCKED + word(), error=True)
    assert not again(call, [typed(word()), called(call), denied])


def test_control_words_typed_while_the_rejected_call_waited_lift_the_hold() -> None:
    call = Call()
    assert not again(call, [typed(word()), called(call), typed(word()), rejected(call)])


def test_must_block_when_the_words_came_while_another_call_waited() -> None:
    first, second = Call(), Call()
    records = [typed(word()), called(first), typed(word()), result(first.id, word()), called(second)]
    assert again(second, [*records, rejected(second)])


def test_must_read_a_rejection_held_in_text_parts() -> None:
    call = Call()
    rejection = rejected(call)
    block = picks.first(rejection[protocol.MESSAGE][protocol.CONTENT])
    block[protocol.CONTENT] = [{protocol.TYPE: protocol.TEXT, protocol.TEXT: block[protocol.CONTENT]}]
    assert again(call, [typed(word()), called(call), rejection])


def test_control_a_rejection_naming_no_call_holds_nothing() -> None:
    call = Call()
    rejection = rejected(call)
    del picks.first(rejection[protocol.MESSAGE][protocol.CONTENT])[protocol.TOOL_USE_ID]
    assert not again(call, [typed(word()), called(call), rejection])


def test_control_a_result_holding_no_text_is_no_rejection() -> None:
    call = Call()
    rejection = rejected(call)
    picks.first(rejection[protocol.MESSAGE][protocol.CONTENT])[protocol.CONTENT] = {word(): word()}
    assert not again(call, [typed(word()), called(call), rejection])


def test_must_defer_with_no_transcript() -> None:
    held = fake_adapters(FakeFiles())
    assert rejection_hold.evaluate(word(), {}, handle.EMPTY, held=held) == (rejection_hold.DEFER, None)


def test_must_name_the_reason_when_it_blocks() -> None:
    call = Call()
    verdict = Bench([typed(word()), called(call), rejected(call)]).evaluate(call.name, call.input)
    assert verdict == (rejection_hold.DENY, messages.text(rejection_hold.REASON))


def test_must_skip_a_line_that_is_no_json_record() -> None:
    call = Call()
    bench = Bench([typed(word()), called(call), rejected(call)], lead=word())
    assert picks.first(bench.evaluate(call.name, call.input)) == rejection_hold.DENY


def test_must_hold_only_the_calls_rejected_since_the_newest_operator_line() -> None:
    first, second = Call(), Call()
    records = [typed(word()), called(first), rejected(first), typed(word()), called(second), rejected(second)]
    assert [again(first, records), again(second, [*records, goal_reprompt()])] == [False, True]


def test_must_hold_a_rejected_db_call_in_the_form_the_dispatcher_judges() -> None:
    call = Call()
    call.name, call.input = protocol.DB_LIST, {protocol.DB_SLUG: word(), protocol.COLLECTION: word()}
    judged = artifact_db_calls.translated_payload({protocol.TOOL_NAME: call.name, protocol.TOOL_INPUT: call.input})
    records = [typed(word()), called(call), rejected(call)]
    assert refused(records, judged[protocol.TOOL_NAME], judged[protocol.TOOL_INPUT])


def test_must_hold_a_rejected_call_made_behind_many_other_calls() -> None:
    calls = [Call() for _ in range(generated.count())]
    held = Call()
    assert again(held, [typed(word()), *(called(each) for each in calls), called(held), rejected(held)])

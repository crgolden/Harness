import json
from functools import reduce
from typing import Any

from harness.hooks import card_owed, goal_check, rejection_hold
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages
from harness.skills.parking_lot import parking_lot
from harness.testing import generated
from tests import picks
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
    said = line(rejection_hold.REJECTION_SENTENCE, word())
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


def refused(records: list[dict[str, Any]], name: str, tool_input: dict[str, Any]) -> bool:
    state = reduce(rejection_hold.fold_record, records, rejection_hold.initial())
    path = folder(word())
    verdict, _ = rejection_hold.evaluate(name, tool_input, path, held=lambda asked: state if asked == path else {})
    return verdict == rejection_hold.DENY


def again(call: Call, records: list[dict[str, Any]]) -> bool:
    return refused(records, call.name, call.input)


def script_call(script: str, words: str) -> Call:
    call = Call()
    call.input = {protocol.COMMAND: rejection_hold.WORD_JOIN.join((word(), folder(script), words))}
    return call


def refused_scripts(records: list[dict[str, Any]]) -> list[str]:
    state = reduce(rejection_hold.fold_record, records, rejection_hold.initial())
    return list(state[rejection_hold.REFUSED_SCRIPTS])


def test_must_name_the_script_and_its_words_a_rejection_with_no_word_refused() -> None:
    script, words = word() + picks.first(rejection_hold.SCRIPT_SUFFIXES), word()
    call = script_call(script, words)
    assert refused_scripts([typed(word()), called(call), rejected(call)]) == [
        rejection_hold.WORD_JOIN.join((script, words))
    ]


def test_must_name_a_rejected_landed_card_command_in_the_words_its_owed_line_quotes() -> None:
    repo = word()
    command = rejection_hold.WORD_JOIN.join(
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
    command = rejection_hold.WORD_JOIN.join(
        (word(), script_path, parking_lot.COMMIT, repo, message_file, parking_lot.CHECKOUT_OPTION, json.dumps(checkout))
    )
    owed = card_owed.REFRESH.format(repo=repo, checkout=checkout, key=word())
    script = rejection_hold.script_call({protocol.COMMAND: command})
    assert script is not None
    assert script in owed


def test_control_a_rejected_call_of_another_repo_is_not_in_the_refresh_line() -> None:
    script_path = json.dumps(folder(word(), goal_check.PARKING_LOT_SCRIPT))
    command = rejection_hold.WORD_JOIN.join((word(), script_path, parking_lot.COMMIT, word()))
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
    quoted = result(call.id, line(word(), rejection_hold.REJECTION_SENTENCE))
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
    assert rejection_hold.evaluate(word(), {}, None, held=lambda path: {}) == (rejection_hold.DEFER, None)


def test_must_name_the_reason_when_it_blocks() -> None:
    call = Call()
    state = {rejection_hold.REFUSED: [rejection_hold.signature(call.name, call.input)]}
    verdict = rejection_hold.evaluate(call.name, call.input, folder(word()), held=lambda path: state)
    assert verdict == (rejection_hold.DENY, messages.text(rejection_hold.REASON))


def test_must_skip_a_line_that_is_no_json_record() -> None:
    state = rejection_hold.initial()
    assert rejection_hold.fold_line(state, word().encode(), generated.number()) is state


def raw(record: dict[str, Any]) -> bytes:
    return json.dumps(record).encode()


def test_must_restart_a_cold_hold_at_a_line_the_operator_wrote() -> None:
    assert [rejection_hold.restarts(raw(typed(word()))), rejection_hold.restarts(raw(goal_set()))] == [True, True]


def test_control_a_goal_reprompt_or_a_line_that_is_no_record_restarts_nothing() -> None:
    assert [rejection_hold.restarts(raw(goal_reprompt())), rejection_hold.restarts(word().encode())] == [False, False]


def test_must_refuse_the_same_calls_folding_from_the_newest_operator_line_as_from_the_first() -> None:
    first, second = Call(), Call()
    earlier = [typed(word()), called(first), rejected(first)]
    turn = [typed(word()), called(second), rejected(second), goal_reprompt()]
    whole = reduce(rejection_hold.fold_record, [*earlier, *turn], rejection_hold.initial())
    tail = reduce(rejection_hold.fold_record, turn, rejection_hold.initial())
    assert (
        whole[rejection_hold.REFUSED]
        == tail[rejection_hold.REFUSED]
        == [rejection_hold.signature(second.name, second.input)]
    )


def test_must_keep_only_the_newest_open_calls() -> None:
    calls = [Call() for _ in range(rejection_hold.OPEN_CALLS_KEPT + generated.count())]
    state = reduce(rejection_hold.fold_record, [called(each) for each in calls], rejection_hold.initial())
    kept = calls[len(calls) - rejection_hold.OPEN_CALLS_KEPT :]
    assert [call_id for call_id, _ in state[rejection_hold.OPEN]] == [each.id for each in kept]

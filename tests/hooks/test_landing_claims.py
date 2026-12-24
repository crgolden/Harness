from collections.abc import Iterator

import pytest

from harness.hooks import landing_claims, landing_words
from harness.shared import (
    claude_code_protocol,
    git_args,
    plain_words,
    safe_names,
    session_home,
    stop_tokens,
    text_lines,
)
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word


@pytest.fixture
def recorded() -> list[BaseException]:
    return []


def verb() -> str:
    return picks.first(landing_words.LANDING_VERBS)


def asking(landing_verb: str = picks.first(landing_words.LANDING_VERBS)) -> str:
    return line(word(), landing_verb, word())


def token_line(token: str, *words: str) -> str:
    return line(token + stop_tokens.TOKEN_COLON, *words)


def needed(*words: str) -> str:
    return token_line(stop_tokens.NEEDED, *words)


def question(*words: str) -> str:
    return line(*words) + stop_tokens.QUESTION_MARK


def lines(*texts: str) -> str:
    return text_lines.LINE_END.join(texts)


def fenced(*texts: str) -> str:
    return lines(plain_words.FENCE, *texts, plain_words.FENCE)


def block() -> str:
    return fenced(generated.text(), generated.blank(), generated.text())


def pointer(pointer_phrase: str = picks.first(landing_claims.POINTER_PHRASES)) -> str:
    return line(landing_claims.POINTER_NOUN, word(), pointer_phrase)


def wait_token(member: str = picks.first((stop_tokens.REFUSING, stop_tokens.QUEUED, stop_tokens.WAITING))) -> str:
    return member


def condition(landing_condition: str = picks.first(landing_claims.LANDING_CONDITIONS)) -> str:
    return landing_condition


def within_reach() -> str:
    return generated.lowercase_token(landing_claims.POINTER_REACH - len(plain_words.SPACE + plain_words.SPACE))


FAILURE = OSError()


def failing_after(entry: dict[str, str]) -> landing_claims.Sessions:
    def read() -> Iterator[dict[str, str]]:
        yield entry
        raise FAILURE

    return read


class Registry:
    def __init__(self) -> None:
        workspace = folder(word())
        self.pattern = session_home.session_name_pattern(workspace)
        prefix = session_home.session_name_prefix(workspace) + session_home.NAME_JOIN
        self.own, self.peer = generated.session_id(), generated.session_id()
        self.own_name = prefix + generated.hex_token(session_home.NAME_SUFFIX_LENGTH)
        self.peer_name = prefix + self.other_suffix()
        self.transcript = transcript_fixtures.placed(folder(word()), self.own)
        self.reads: list[handle.Session] = []
        self.errors: list[BaseException] = []

    def other_suffix(self) -> str:
        found = generated.hex_token(session_home.NAME_SUFFIX_LENGTH)
        return found if not self.own_name.endswith(found) else self.other_suffix()

    def sessions(self) -> list[dict[str, str]]:
        self.reads.append(self.transcript)
        return [
            {claude_code_protocol.REGISTRY_SESSION_ID: self.own, claude_code_protocol.REGISTRY_NAME: self.own_name},
            {claude_code_protocol.REGISTRY_SESSION_ID: self.peer, claude_code_protocol.REGISTRY_NAME: self.peer_name},
        ]

    def asked(self, text: str) -> str | None:
        return landing_claims.peer_landing_asked(
            text, self.transcript, self.sessions, self.errors.append, lambda: self.pattern
        )


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_must_read_a_landing_verb_as_an_ask(landing_verb: str) -> None:
    assert landing_claims.asks_to_land(asking(landing_verb))


@pytest.mark.parametrize("noun_determiner", landing_claims.NOUN_DETERMINERS)
def test_control_a_verb_after_a_determiner_is_a_noun(noun_determiner: str) -> None:
    assert not landing_claims.asks_to_land(line(noun_determiner, verb()))


@pytest.mark.parametrize("noun_determiner", landing_claims.NOUN_DETERMINERS)
def test_control_a_verb_after_a_determiner_and_a_modifier_is_a_noun(noun_determiner: str) -> None:
    assert not landing_claims.asks_to_land(line(noun_determiner, word(), verb()))


@pytest.mark.parametrize("verb_lead", landing_claims.VERB_LEADS)
@pytest.mark.parametrize("noun_determiner", landing_claims.NOUN_DETERMINERS)
def test_must_read_a_verb_after_a_determiner_led_by_a_verb_as_an_ask(verb_lead: str, noun_determiner: str) -> None:
    lead = verb_lead
    determiner = noun_determiner
    assert landing_claims.asks_to_land(line(lead, determiner, word(), verb()))


@pytest.mark.parametrize("noun_determiner", landing_claims.NOUN_DETERMINERS)
def test_must_read_a_verb_after_each_determiner_and_an_addressee_as_an_ask(noun_determiner: str) -> None:
    assert landing_claims.asks_to_land(line(noun_determiner, picks.first(landing_claims.NOT_MODIFIERS), verb()))


@pytest.mark.parametrize("addressee", landing_claims.NOT_MODIFIERS)
def test_must_read_a_verb_after_a_determiner_and_each_addressee_as_an_ask(addressee: str) -> None:
    assert landing_claims.asks_to_land(line(picks.first(landing_claims.NOUN_DETERMINERS), addressee, verb()))


@pytest.mark.parametrize("following_noun", landing_claims.FOLLOWING_NOUNS)
def test_control_a_verb_before_a_following_noun_names_a_thing(following_noun: str) -> None:
    assert not landing_claims.asks_to_land(line(word(), verb(), following_noun))


def test_control_a_verb_run_into_a_longer_word_asks_nothing() -> None:
    assert not landing_claims.asks_to_land(line(word(), verb() + word()))


def test_control_a_compound_asks_nothing() -> None:
    assert not landing_claims.asks_to_land(line(word(), verb() + landing_words.COMPOUND_MARK + word()))


@pytest.mark.parametrize("not_landing_noun", landing_words.NOT_LANDING_NOUNS)
def test_control_a_verb_naming_a_notification_asks_nothing(not_landing_noun: str) -> None:
    assert not landing_claims.asks_to_land(line(word(), verb(), not_landing_noun))


def test_must_read_a_needed_line_asking_to_land() -> None:
    assert landing_claims.landing_asked(needed(asking()))


def test_must_read_a_closing_question_asking_to_land() -> None:
    assert landing_claims.landing_asked(lines(generated.text(), question(asking())))


def test_must_read_every_question_sentence_of_the_closing_line() -> None:
    text = lines(generated.text(), question(word(), word()) + plain_words.SPACE + question(asking()))
    assert landing_claims.landing_asked(text)


@pytest.mark.parametrize("landing_condition", landing_claims.LANDING_CONDITIONS)
@pytest.mark.parametrize("member", [stop_tokens.REFUSING, stop_tokens.QUEUED, stop_tokens.WAITING])
def test_must_read_a_wait_line_conditioned_on_a_landing(landing_condition: str, member: str) -> None:
    assert landing_claims.landing_asked(
        token_line(wait_token(member=member), condition(landing_condition=landing_condition), asking())
    )


def test_control_a_wait_line_naming_a_landing_on_no_condition_asks_nothing() -> None:
    assert not landing_claims.landing_asked(token_line(wait_token(), asking()))


def test_control_a_landing_past_the_conditions_reach_asks_nothing() -> None:
    reach = generated.lowercase_token(landing_claims.LANDING_REACH)
    assert not landing_claims.landing_asked(token_line(wait_token(), condition(), reach, verb()))


def test_control_a_status_line_naming_a_landing_asks_nothing() -> None:
    assert not landing_claims.landing_asked(lines(generated.text(), asking()))


def test_control_a_fenced_landing_ask_asks_nothing() -> None:
    assert not landing_claims.landing_asked(fenced(needed(asking())))


def test_control_no_text_asks_nothing() -> None:
    assert not landing_claims.landing_asked(None)


def test_must_owe_a_block_for_a_landing_ask_with_none() -> None:
    assert landing_claims.commit_ask_without_message(needed(asking()))


@pytest.mark.parametrize("pointer_phrase", landing_claims.POINTER_PHRASES)
def test_must_owe_a_block_for_a_landing_ask_pointing_elsewhere(pointer_phrase: str) -> None:
    assert landing_claims.commit_ask_without_message(
        lines(block(), pointer(pointer_phrase=pointer_phrase), needed(asking()))
    )


def test_control_a_landing_ask_carrying_its_block_owes_nothing() -> None:
    assert not landing_claims.commit_ask_without_message(lines(block(), needed(asking())))


def test_control_a_stop_asking_no_landing_owes_nothing() -> None:
    assert not landing_claims.commit_ask_without_message(needed(generated.text()))


def test_control_no_text_owes_nothing() -> None:
    assert not landing_claims.commit_ask_without_message(None)


def test_must_withhold_with_no_text() -> None:
    assert landing_claims.withholds_a_commit_block(None)


def test_must_withhold_with_no_fence() -> None:
    assert landing_claims.withholds_a_commit_block(generated.text())


def test_must_withhold_with_a_pointer_in_prose() -> None:
    assert landing_claims.withholds_a_commit_block(lines(block(), pointer()))


def test_must_withhold_with_a_pointer_in_capitals() -> None:
    assert landing_claims.withholds_a_commit_block(lines(block(), pointer().upper()))


@pytest.mark.parametrize("pointer_phrase", landing_claims.POINTER_PHRASES)
def test_must_withhold_with_a_plural_pointer(pointer_phrase: str) -> None:
    phrase = pointer_phrase
    plural = landing_claims.POINTER_NOUN + landing_claims.POINTER_PLURAL
    assert landing_claims.withholds_a_commit_block(lines(block(), line(plural, phrase)))


@pytest.mark.parametrize("pointer_phrase", landing_claims.POINTER_PHRASES)
def test_must_withhold_with_a_pointer_at_its_reach(pointer_phrase: str) -> None:
    phrase = pointer_phrase
    text = line(landing_claims.POINTER_NOUN, within_reach(), phrase)
    assert landing_claims.withholds_a_commit_block(lines(block(), text))


@pytest.mark.parametrize("pointer_phrase", landing_claims.POINTER_PHRASES)
def test_control_a_pointer_past_its_reach_withholds_nothing(pointer_phrase: str) -> None:
    reach = generated.lowercase_token(landing_claims.POINTER_REACH)
    phrase = pointer_phrase
    assert not landing_claims.withholds_a_commit_block(lines(block(), line(landing_claims.POINTER_NOUN, reach, phrase)))


def test_control_a_pointer_inside_the_block_withholds_nothing() -> None:
    assert not landing_claims.withholds_a_commit_block(fenced(generated.text(), pointer()))


def test_control_a_pointer_in_double_quotes_withholds_nothing() -> None:
    assert not landing_claims.withholds_a_commit_block(lines(block(), line(word(), quoted(pointer()))))


def test_control_a_pointer_in_curly_quotes_withholds_nothing() -> None:
    curly = plain_words.CURLY_OPEN + pointer() + plain_words.CURLY_CLOSE
    assert not landing_claims.withholds_a_commit_block(lines(block(), line(word(), curly)))


def test_control_a_block_with_no_pointer_withholds_nothing() -> None:
    assert not landing_claims.withholds_a_commit_block(lines(block(), generated.text()))


def test_must_name_a_peer_a_landing_ask_names_by_its_short_id() -> None:
    registry = Registry()
    assert registry.asked(needed(asking(), registry.peer[: safe_names.SHORT_ID_LENGTH])) == registry.peer


def test_must_name_a_peer_a_landing_ask_names_by_its_full_id() -> None:
    registry = Registry()
    assert registry.asked(needed(asking(), registry.peer)) == registry.peer


def test_must_name_a_peer_a_landing_ask_names_by_its_session_name() -> None:
    registry = Registry()
    assert registry.asked(question(asking(), registry.peer_name)) == registry.peer_name


def test_control_this_sessions_own_name_names_no_peer() -> None:
    registry = Registry()
    assert registry.asked(needed(asking(), registry.own_name)) is None


def test_control_an_id_run_into_a_word_names_no_peer() -> None:
    registry = Registry()
    assert registry.asked(needed(asking(), word() + registry.peer)) is None


def test_control_a_name_with_a_longer_suffix_names_no_peer() -> None:
    registry = Registry()
    assert registry.asked(needed(asking(), registry.peer_name + word())) is None


def test_control_a_peer_named_with_no_landing_ask_reads_no_registry() -> None:
    registry = Registry()
    assert (registry.asked(needed(generated.text(), registry.peer)), registry.reads) == (None, [])


def test_must_keep_the_ids_read_before_a_registry_failure_and_record_it(recorded: list[BaseException]) -> None:
    peer = generated.session_id()
    read = failing_after({claude_code_protocol.REGISTRY_SESSION_ID: peer})
    found = landing_claims.split_registry(read, generated.session_id(), recorded.append)
    assert (found, recorded) == (([peer], set()), [FAILURE])


def test_control_no_session_id_names_no_session() -> None:
    assert landing_claims.names_session_id(line(word(), generated.session_id()), None) is False


def test_control_no_text_asks_no_landing() -> None:
    assert landing_claims.landing_asks(None) == []


def test_control_no_text_claims_nothing_unlanded() -> None:
    assert landing_claims.unlanded_claim_without_fetch(None, []) is None


def test_must_keep_this_sessions_name_apart_from_its_peers(recorded: list[BaseException]) -> None:
    own, name, peer = generated.session_id(), word(), generated.session_id()
    entries = [
        {claude_code_protocol.REGISTRY_SESSION_ID: own, claude_code_protocol.REGISTRY_NAME: name.upper()},
        {claude_code_protocol.REGISTRY_SESSION_ID: peer},
        {claude_code_protocol.REGISTRY_NAME: word()},
    ]
    assert landing_claims.split_registry(lambda: entries, own, recorded.append) == ([peer], {name})


@pytest.mark.parametrize("negation", landing_claims.NEGATIONS)
@pytest.mark.parametrize("unlanded_state", landing_claims.UNLANDED_STATES)
def test_must_name_a_queued_unlanded_claim_with_no_fetch(negation: str, unlanded_state: str) -> None:
    claim = line(negation, unlanded_state)
    text = token_line(stop_tokens.QUEUED, word(), claim)
    assert landing_claims.unlanded_claim_without_fetch(text, [line(git_args.GIT, word())]) == (
        landing_claims.QUEUED,
        claim,
    )


@pytest.mark.parametrize("unlanded_word", landing_claims.UNLANDED_WORDS)
def test_must_name_a_needed_unlanded_word_with_no_fetch(unlanded_word: str) -> None:
    claim = unlanded_word
    assert landing_claims.unlanded_claim_without_fetch(needed(word(), claim), []) == (landing_claims.NEEDED, claim)


@pytest.mark.parametrize("negation", landing_claims.NEGATIONS)
@pytest.mark.parametrize("unlanded_state", landing_claims.UNLANDED_STATES)
def test_must_name_words_between_the_negation_and_the_state(negation: str, unlanded_state: str) -> None:
    claim = line(negation, word(), unlanded_state)
    assert landing_claims.unlanded_claim_without_fetch(needed(word(), claim), []) == (landing_claims.NEEDED, claim)


@pytest.mark.parametrize("origin_lack", landing_claims.ORIGIN_LACKS)
def test_must_name_origin_lacking_the_change(origin_lack: str) -> None:
    claim = line(landing_claims.ORIGIN, origin_lack)
    assert landing_claims.unlanded_claim_without_fetch(needed(word(), claim), []) == (landing_claims.NEEDED, claim)


@pytest.mark.parametrize("origin_place", landing_claims.ORIGIN_PLACES)
def test_must_name_a_change_placed_against_origin(origin_place: str) -> None:
    claim = line(origin_place, landing_claims.ORIGIN)
    assert landing_claims.unlanded_claim_without_fetch(needed(word(), claim), []) == (landing_claims.NEEDED, claim)


@pytest.mark.parametrize("fetch_verb", landing_claims.FETCH_VERBS)
@pytest.mark.parametrize("unlanded_word", landing_claims.UNLANDED_WORDS)
def test_control_a_fetch_this_turn_makes_the_claim_current(fetch_verb: str, unlanded_word: str) -> None:
    fetch = line(git_args.GIT, word(), fetch_verb, word())
    text = needed(word(), unlanded_word)
    assert landing_claims.unlanded_claim_without_fetch(text, [fetch]) is None


def test_control_a_line_claiming_nothing_about_origin_is_no_claim() -> None:
    assert landing_claims.unlanded_claim_without_fetch(needed(generated.text()), []) is None


@pytest.mark.parametrize("unlanded_word", landing_claims.UNLANDED_WORDS)
def test_control_a_claim_on_a_wait_line_is_not_judged(unlanded_word: str) -> None:
    text = token_line(stop_tokens.WAITING, unlanded_word)
    assert landing_claims.unlanded_claim_without_fetch(text, []) is None


@pytest.mark.parametrize("unlanded_word", landing_claims.UNLANDED_WORDS)
def test_control_a_fenced_claim_is_not_judged(unlanded_word: str) -> None:
    text = fenced(needed(unlanded_word))
    assert landing_claims.unlanded_claim_without_fetch(text, []) is None


def test_must_take_each_closing_question_sentence_with_its_mark() -> None:
    first, second = question(word(), word()), question(word())
    assert landing_claims.question_sentences(first + plain_words.SPACE + second) == [first, plain_words.SPACE + second]

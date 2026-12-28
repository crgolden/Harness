import copy
import os
from collections.abc import Callable, Mapping

from harness.hooks import goal_pin, work_product_checks
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, gates_checkout, plain_words, stop_tokens, text_lines, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.parked_bench import Bench, Record, feedback, user, words
from tests.transcript_records import rejection


class UnreadableFiles(FakeFiles):
    def __init__(self, unreadable: str) -> None:
        super().__init__()
        self.unreadable = unreadable

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        if path == self.unreadable:
            raise PermissionError(path)
        return super().read_text(path, errors)


class Workbench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.bench = Bench()
        if files is not None:
            self.bench.files = files
        self.files = self.bench.files
        self.environ: dict[str, str] = {}
        self.errors: list[BaseException] = []
        self.asked: list[handle.Session] = []
        self.refusal: Exception | None = None

    def live(self) -> work_product_checks.Checks:
        return work_product_checks.process_checks(fake_adapters(self.files))

    def checks(self) -> work_product_checks.Checks:
        return copy.replace(
            self.live(), saying=self.saying, newest=self.newest, environ=self.environ, record=self.errors.append
        )

    def read(self, transcript: handle.Session) -> None:
        self.asked.append(transcript)
        if self.refusal is not None:
            raise self.refusal

    def saying(self, transcript: handle.Session, says: session.Says, key: str) -> list[session.OperatorMessage]:
        self.read(transcript)
        return self.live().saying(transcript, says, key)

    def newest(self, transcript: handle.Session) -> session.OperatorMessage | None:
        self.read(transcript)
        return self.live().newest(transcript)

    def said(self, *records: Record) -> None:
        self.bench.write(list(records))

    def corpus(self, quote: str) -> list[str]:
        return work_product_checks.operator_corpus(self.bench.transcript, quote, checks=self.checks())

    def folder(self) -> str:
        return os.path.join(self.files.temp, generated.lowercase_token())

    def doc(self, folder: str, name: str, text: str) -> str:
        path = os.path.join(folder, name)
        self.files.write_text(path, text)
        return path

    def rules(self, workspace: str | None, home: str | None = None, gates: str | None = None) -> list[str]:
        return work_product_checks.rule_corpus(workspace, home, gates, checks=self.checks())

    def claim(self, text: str) -> str | None:
        return work_product_checks.operator_claim_problem(text, self.bench.transcript, checks=self.checks())

    def refusal_of(
        self,
        text: str,
        workspace: str | None = None,
        home: str | None = None,
        worked: Callable[[], bool] | None = None,
    ) -> str | None:
        return work_product_checks.refusal_basis_problem(
            text,
            self.bench.transcript,
            workspace or self.folder(),
            home or self.folder(),
            worked,
            self.folder(),
            checks=self.checks(),
        )


def human(text: str) -> Record:
    return user(text, None, **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}})


def peer(text: str) -> Record:
    return user(text, None, **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER}})


def queued(text: str) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.PROMPT: text,
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def riding(text: str) -> Record:
    result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: generated.lowercase_token()}
    return user([result, {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}])


def rejected(text: str) -> Record:
    return rejection(text, generated.lowercase_token())


def summary(text: str) -> Record:
    marks = {protocol.IS_COMPACT_SUMMARY: True, protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}}
    return user(text, None, **marks)


def normal(text: str) -> str:
    return goal_pin.normalised_words(text)


def quoted(text: str) -> str:
    return plain_words.DOUBLE_QUOTE + text + plain_words.DOUBLE_QUOTE


def refusing(*parts: str) -> str:
    return stop_tokens.REFUSING + stop_tokens.TOKEN_COLON + plain_words.SPACE + plain_words.SPACE.join(parts)


def phrase(*parts: str) -> str:
    return plain_words.SPACE.join(parts)


def you_said() -> str:
    return phrase(picks.first(work_product_checks.YOU_FORMS), picks.first(work_product_checks.CLAIM_VERBS))


def claim_line(*quotes: str) -> str:
    return phrase(generated.text(), you_said(), *quotes, generated.text())


def asked(request: str) -> tuple[Workbench, str]:
    bench = Workbench()
    newest = phrase(
        words(work_product_checks.REFUSAL_QUOTE_WORDS), request, words(work_product_checks.REFUSAL_QUOTE_WORDS)
    )
    bench.said(
        human(words(work_product_checks.REFUSAL_QUOTE_WORDS + work_product_checks.REFUSAL_QUOTE_WORDS)), human(newest)
    )
    return bench, newest


def gates_environ(gates: str) -> Mapping[str, str]:
    return {gates_checkout.GATE_LIBRARY: os.path.join(gates, generated.lowercase_token())}


MARK = generated.lowercase_token()


def marked() -> str:
    return phrase(generated.text(), MARK, generated.text())


def test_must_hold_every_operator_shape_saying_the_quote_in_file_order() -> None:
    bench, typed, mid, rider, refusal = Workbench(), marked(), marked(), marked(), marked()
    bench.said(human(typed), queued(mid), riding(rider), rejected(refusal.upper()))
    assert bench.corpus(MARK) == [normal(typed), normal(mid), normal(rider), normal(refusal)]


def test_control_an_operator_message_not_saying_the_quote_is_left_out() -> None:
    bench, typed = Workbench(), marked()
    bench.said(human(generated.text()), human(typed))
    assert bench.corpus(MARK) == [normal(typed)]


def test_control_a_peer_message_is_not_the_operators() -> None:
    bench = Workbench()
    bench.said(peer(marked()))
    assert bench.corpus(MARK) == []


def test_control_stop_feedback_is_not_the_operators() -> None:
    bench = Workbench()
    bench.said(feedback(marked()))
    assert bench.corpus(MARK) == []


def test_control_a_compaction_summary_is_not_the_operators() -> None:
    bench = Workbench()
    bench.said(summary(marked()))
    assert bench.corpus(MARK) == []


def test_control_a_tool_result_with_no_rider_is_not_the_operators() -> None:
    bench = Workbench()
    bench.said(user([{protocol.TYPE: protocol.TOOL_RESULT, protocol.CONTENT: marked()}]))
    assert bench.corpus(MARK) == []


def test_control_a_rejection_with_no_feedback_adds_nothing() -> None:
    bench, typed = Workbench(), marked()
    bench.said(human(typed), rejected(generated.blank()))
    assert bench.corpus(MARK) == [normal(typed)]


def test_must_read_the_corpus_from_the_transcript_it_was_handed() -> None:
    bench = Workbench()
    bench.said(human(marked()))
    bench.corpus(MARK)
    assert bench.asked == [bench.bench.transcript]


def test_control_a_missing_transcript_gives_no_operator_words() -> None:
    assert Workbench().corpus(MARK) == []


def test_control_no_transcript_reads_nothing() -> None:
    bench = Workbench()
    assert work_product_checks.operator_corpus(handle.EMPTY, MARK, checks=bench.checks()) == []
    assert bench.asked == []


def test_must_read_the_corpus_once_for_a_quote_two_claims_repeat() -> None:
    bench, request = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(request))
    claims = text_lines.LINE_END.join([claim_line(quoted(request)), claim_line(quoted(request))])
    bench.claim(claims)
    assert bench.asked == [bench.bench.transcript]


def test_must_read_only_the_newest_operator_message_for_a_refusal_quoting_the_request() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    bench.refusal_of(refusing(quoted(request)))
    assert bench.asked == [bench.bench.transcript]


def test_must_name_every_markdown_doc_at_the_gates_root_in_name_order() -> None:
    bench = Workbench()
    gates = bench.folder()
    later = bench.doc(gates, workspace_names.CLAUDE_MD, generated.text())
    first = bench.doc(gates, workspace_names.AGENTS_MD, generated.text())
    assert work_product_checks.gates_rule_docs(gates, checks=bench.checks()) == [first, later]


def test_must_name_a_doc_whose_extension_is_in_capitals() -> None:
    bench = Workbench()
    gates = bench.folder()
    doc = bench.doc(gates, generated.file_name(workspace_names.MARKDOWN_SUFFIX.upper()), generated.text())
    assert work_product_checks.gates_rule_docs(gates, checks=bench.checks()) == [doc]


def test_control_a_file_that_is_no_markdown_is_no_rule_doc() -> None:
    bench = Workbench()
    gates = bench.folder()
    bench.doc(gates, generated.lowercase_token(), generated.text())
    assert work_product_checks.gates_rule_docs(gates, checks=bench.checks()) == []


def test_control_no_gates_checkout_names_no_rule_doc() -> None:
    assert work_product_checks.gates_rule_docs(None, checks=Workbench().checks()) == []


def test_control_a_gates_root_that_cannot_be_listed_names_no_rule_doc() -> None:
    bench = Workbench()
    assert work_product_checks.gates_rule_docs(bench.folder(), checks=bench.checks()) == []


def test_must_read_the_global_rules_under_the_home_it_is_handed() -> None:
    bench, rule = Workbench(), generated.text()
    home = bench.folder()
    bench.doc(os.path.join(home, claude_temp.CLAUDE_FOLDER), workspace_names.CLAUDE_MD, rule)
    assert bench.rules(bench.folder(), home, bench.folder()) == [normal(rule)]


def test_must_read_the_global_rules_under_the_environments_profile_when_handed_no_home() -> None:
    bench, rule = Workbench(), generated.text()
    home = bench.folder()
    bench.environ[env_names.USERPROFILE] = home
    bench.doc(os.path.join(home, claude_temp.CLAUDE_FOLDER), workspace_names.CLAUDE_MD, rule)
    assert bench.rules(bench.folder(), None, bench.folder()) == [normal(rule)]


def test_control_a_home_without_global_rules_contributes_none() -> None:
    bench = Workbench()
    assert bench.rules(bench.folder(), bench.folder(), bench.folder()) == []


def test_must_read_the_workspace_claude_and_agents_docs_in_that_order() -> None:
    bench, claude, agents = Workbench(), generated.text(), generated.text()
    workspace = bench.folder()
    bench.doc(workspace, workspace_names.AGENTS_MD, agents)
    bench.doc(workspace, workspace_names.CLAUDE_MD, claude)
    assert bench.rules(workspace, bench.folder(), bench.folder()) == [normal(claude), normal(agents)]


def test_must_read_every_markdown_doc_under_the_configured_docs_folder() -> None:
    bench, rule, nested, docs = Workbench(), generated.text(), generated.text(), generated.uppercase_token()
    bench.environ[env_names.HARNESS_DOCS_FOLDER] = docs
    agents = os.path.join(bench.folder(), docs)
    bench.doc(agents, generated.file_name(workspace_names.MARKDOWN_SUFFIX), rule)
    bench.doc(
        os.path.join(agents, generated.lowercase_token()), generated.file_name(workspace_names.MARKDOWN_SUFFIX), nested
    )
    found = bench.rules(os.path.dirname(agents), bench.folder(), bench.folder())
    assert sorted(found) == sorted([normal(rule), normal(nested)])


def test_control_a_file_under_the_docs_folder_that_is_no_markdown_is_no_rule() -> None:
    bench, docs = Workbench(), generated.uppercase_token()
    workspace = bench.folder()
    bench.environ[env_names.HARNESS_DOCS_FOLDER] = docs
    bench.doc(os.path.join(workspace, docs), generated.lowercase_token(), generated.text())
    assert bench.rules(workspace, bench.folder(), bench.folder()) == []


def test_control_no_configured_docs_folder_reads_no_doc_beyond_the_index_files() -> None:
    bench, docs = Workbench(), generated.uppercase_token()
    workspace = bench.folder()
    bench.doc(os.path.join(workspace, docs), generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.text())
    assert bench.rules(workspace, bench.folder(), bench.folder()) == []


def test_must_read_the_rule_docs_of_the_gates_checkout_the_environment_names() -> None:
    bench, rule = Workbench(), generated.text()
    gates = bench.folder()
    bench.environ.update(gates_environ(gates))
    bench.doc(gates, generated.file_name(workspace_names.MARKDOWN_SUFFIX), rule)
    assert bench.rules(bench.folder(), bench.folder()) == [normal(rule)]


def test_must_read_the_gates_checkout_it_is_handed_over_the_environments() -> None:
    bench, rule = Workbench(), generated.text()
    gates, named = bench.folder(), bench.folder()
    bench.environ.update(gates_environ(named))
    bench.doc(named, generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.text())
    bench.doc(gates, generated.file_name(workspace_names.MARKDOWN_SUFFIX), rule)
    assert bench.rules(bench.folder(), bench.folder(), gates) == [normal(rule)]


def test_control_a_rule_doc_that_cannot_be_read_adds_nothing() -> None:
    home = os.path.join(FakeFiles().temp, generated.lowercase_token())
    global_rules = os.path.join(home, claude_temp.CLAUDE_FOLDER, workspace_names.CLAUDE_MD)
    bench, rule = Workbench(UnreadableFiles(global_rules)), generated.text()
    gates = bench.folder()
    bench.doc(os.path.dirname(global_rules), workspace_names.CLAUDE_MD, generated.text())
    bench.doc(gates, generated.file_name(workspace_names.MARKDOWN_SUFFIX), rule)
    assert bench.rules(bench.folder(), home, gates) == [normal(rule)]


def test_must_pass_a_claim_quoting_four_words_of_an_operator_message() -> None:
    bench, request = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(phrase(generated.text(), request, generated.text())))
    assert bench.claim(claim_line(quoted(request))) is None


def test_must_pass_a_claim_quoting_the_operator_in_curly_quotes() -> None:
    bench, request = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(request))
    curly = plain_words.CURLY_OPEN + request + plain_words.CURLY_CLOSE
    assert bench.claim(claim_line(curly)) is None


def contracted() -> str:
    return generated.lowercase_token() + plain_words.APOSTROPHE + generated.lowercase_token()


def test_must_pass_a_claim_quoting_operator_words_that_hold_an_apostrophe() -> None:
    bench, request = Workbench(), phrase(contracted(), words(work_product_checks.REFUSAL_QUOTE_WORDS))
    bench.said(human(phrase(generated.text(), request, generated.text())))
    assert bench.claim(claim_line(quoted(request))) is None


def test_must_pass_a_quote_whose_apostrophe_the_operator_wrote_curly() -> None:
    bench, request = Workbench(), phrase(contracted(), words(work_product_checks.REFUSAL_QUOTE_WORDS))
    bench.said(human(request.replace(plain_words.APOSTROPHE, picks.first(plain_words.CURLY_APOSTROPHES))))
    assert bench.claim(claim_line(quoted(request))) is None


def test_must_refuse_invented_words_that_hold_an_apostrophe() -> None:
    bench, invented = Workbench(), phrase(contracted(), words(work_product_checks.REFUSAL_QUOTE_WORDS))
    bench.said(human(phrase(contracted(), generated.text())))
    shown = invented[: work_product_checks.QUOTE_WIDTH]
    assert bench.claim(claim_line(quoted(invented))) == work_product_checks.NOT_THEIR_WORDS.format(quote=shown)


def test_must_refuse_a_claim_that_quotes_nothing_naming_its_line() -> None:
    bench, line = Workbench(), claim_line()
    bench.said(human(generated.text()))
    assert bench.claim(line) == work_product_checks.UNQUOTED_CLAIM.format(line=line)


def test_must_cut_an_unquoted_claim_line_to_its_width() -> None:
    bench = Workbench()
    line = phrase(you_said(), words(work_product_checks.CLAIM_WIDTH))
    bench.said(human(generated.text()))
    shown = line[: work_product_checks.CLAIM_WIDTH]
    assert bench.claim(line) == work_product_checks.UNQUOTED_CLAIM.format(line=shown)


def test_control_a_quote_one_word_short_is_no_quote() -> None:
    *short, _ = words(work_product_checks.REFUSAL_QUOTE_WORDS).split()
    bench, line = Workbench(), claim_line(quoted(phrase(*short)))
    bench.said(human(generated.text()))
    assert bench.claim(line) == work_product_checks.UNQUOTED_CLAIM.format(line=line)


def test_must_refuse_a_claim_quoting_words_no_operator_wrote() -> None:
    bench, invented = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(generated.text()))
    assert bench.claim(claim_line(quoted(invented))) == work_product_checks.NOT_THEIR_WORDS.format(quote=invented)


def test_must_cut_a_quote_no_operator_wrote_to_its_width() -> None:
    bench, invented = Workbench(), words(work_product_checks.QUOTE_WIDTH)
    bench.said(human(generated.text()))
    shown = invented[: work_product_checks.QUOTE_WIDTH]
    assert bench.claim(claim_line(quoted(invented))) == work_product_checks.NOT_THEIR_WORDS.format(quote=shown)


def test_control_other_quoted_text_beside_the_operators_words_stands() -> None:
    bench, request = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(request))
    assert bench.claim(claim_line(quoted(words(work_product_checks.REFUSAL_QUOTE_WORDS)), quoted(request))) is None


def test_must_refuse_a_claim_in_the_body_of_a_reply_naming_that_line() -> None:
    bench, line = Workbench(), claim_line()
    bench.said(human(generated.text()))
    reply = text_lines.LINE_END.join([generated.text(), line, generated.text()])
    assert bench.claim(reply) == work_product_checks.UNQUOTED_CLAIM.format(line=line)


def test_control_a_blockquote_of_a_claim_is_no_claim() -> None:
    bench = Workbench()
    assert bench.claim(phrase(work_product_checks.BLOCKQUOTE, claim_line())) is None
    assert bench.asked == []


def test_control_a_claim_inside_a_fence_is_no_claim() -> None:
    bench = Workbench()
    fence = plain_words.FENCE
    assert bench.claim(text_lines.LINE_END.join([fence, claim_line(), fence])) is None
    assert bench.asked == []


def test_control_a_reply_claiming_nothing_reads_no_operator_message() -> None:
    bench = Workbench()
    assert bench.claim(generated.text()) is None
    assert bench.asked == []


def test_must_read_a_contracted_you_and_a_claim_verb_as_a_claim() -> None:
    line = phrase(picks.second(work_product_checks.YOU_FORMS), picks.last(work_product_checks.CLAIM_VERBS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_you_have_and_a_claim_verb_as_a_claim() -> None:
    line = phrase(picks.last(work_product_checks.YOU_FORMS), picks.second(work_product_checks.CLAIM_VERBS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_per_your_as_a_claim() -> None:
    line = phrase(generated.text(), work_product_checks.PER_YOUR, generated.text())
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_as_you_and_its_verb_as_a_claim() -> None:
    line = phrase(work_product_checks.AS_YOU, picks.last(work_product_checks.AS_YOU_VERBS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_your_and_an_act_as_a_claim() -> None:
    line = phrase(work_product_checks.YOUR, picks.first(work_product_checks.YOUR_ACTS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_at_your_and_an_act_as_a_claim() -> None:
    line = phrase(work_product_checks.AT_YOUR, picks.last(work_product_checks.AT_YOUR_ACTS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_your_message_and_its_verb_as_a_claim() -> None:
    line = phrase(
        work_product_checks.YOUR,
        picks.first(work_product_checks.YOUR_MESSAGES),
        picks.last(work_product_checks.MESSAGE_VERBS),
    )
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_your_rulings_and_a_link_as_a_claim() -> None:
    ruling = picks.last(work_product_checks.YOUR_RULINGS) + work_product_checks.PLURAL
    line = phrase(work_product_checks.YOUR, ruling, picks.first(work_product_checks.RULING_LINKS))
    assert work_product_checks.claim_lines(line) == [line]


def test_must_read_a_claim_in_capitals() -> None:
    line = you_said().upper()
    assert work_product_checks.claim_lines(line) == [line]


def test_control_your_ruling_with_no_link_is_no_claim() -> None:
    line = phrase(work_product_checks.YOUR, picks.first(work_product_checks.YOUR_RULINGS), generated.lowercase_token())
    assert work_product_checks.claim_lines(line) == []


def test_control_a_claim_verb_running_into_another_word_is_no_claim() -> None:
    assert work_product_checks.claim_lines(you_said() + generated.lowercase_token()) == []


def test_must_record_the_error_a_claim_check_raised_and_pass_the_claim() -> None:
    bench = Workbench()
    bench.said(human(generated.text()))
    bench.refusal = OSError(generated.text())
    assert bench.claim(claim_line(quoted(words(work_product_checks.REFUSAL_QUOTE_WORDS)))) is None
    assert bench.errors == [bench.refusal]


def test_must_pass_a_refusal_quoting_four_words_of_the_newest_message() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    assert bench.refusal_of(refusing(generated.text(), quoted(request))) is None


def test_must_match_a_refusal_quote_across_case_and_punctuation() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    shouted = stop_tokens.QUESTION_MARK.join(request.upper().split())
    assert bench.refusal_of(refusing(quoted(shouted))) is None


def test_must_refuse_a_refusal_quoting_only_an_earlier_message() -> None:
    bench, earlier = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(earlier), human(generated.text()))
    assert bench.refusal_of(refusing(quoted(earlier))) == work_product_checks.EARLIER_MESSAGE.format(quote=earlier)


def test_control_an_earlier_message_beside_the_request_stands() -> None:
    bench, earlier, request = (
        Workbench(),
        words(work_product_checks.REFUSAL_QUOTE_WORDS),
        words(work_product_checks.REFUSAL_QUOTE_WORDS),
    )
    bench.said(human(earlier), human(request))
    assert bench.refusal_of(refusing(quoted(request), quoted(earlier))) is None


def test_must_refuse_a_refusal_written_after_work_on_the_request() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    problem = bench.refusal_of(refusing(quoted(request)), worked=lambda: True)
    assert problem == work_product_checks.REQUEST_WORKED_PROBLEM


def test_control_a_refusal_with_no_work_on_the_request_stands() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    assert bench.refusal_of(refusing(quoted(request)), worked=lambda: False) is None


def test_must_pass_a_refusal_quoting_the_whole_of_a_short_newest_message() -> None:
    bench, request = Workbench(), generated.lowercase_token()
    bench.said(human(words(work_product_checks.REFUSAL_QUOTE_WORDS)), human(request))
    assert bench.refusal_of(refusing(quoted(request), generated.text())) is None


def test_control_part_of_a_short_newest_message_quotes_nothing() -> None:
    bench, kept = Workbench(), generated.lowercase_token()
    bench.said(human(phrase(kept, generated.lowercase_token())))
    problem = bench.refusal_of(refusing(quoted(kept), generated.text()))
    assert problem == work_product_checks.QUOTES_NOTHING_IT_RESTS_ON


def test_must_refuse_a_refusal_quoting_nothing() -> None:
    bench, _newest = asked(words(work_product_checks.REFUSAL_QUOTE_WORDS))
    assert bench.refusal_of(refusing(generated.text())) == work_product_checks.QUOTES_NOTHING_IT_RESTS_ON


def test_must_refuse_a_refusal_quoting_three_words_of_the_request() -> None:
    *short, _ = words(work_product_checks.REFUSAL_QUOTE_WORDS).split()
    request = phrase(*short)
    bench, _newest = asked(request)
    assert bench.refusal_of(refusing(quoted(request))) == work_product_checks.QUOTES_NOTHING_IT_RESTS_ON


def test_control_a_refusing_line_inside_a_fence_quotes_nothing() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    fence = plain_words.FENCE
    text = text_lines.LINE_END.join([fence, refusing(quoted(request)), fence])
    assert bench.refusal_of(text) == work_product_checks.QUOTES_NOTHING_IT_RESTS_ON


def test_must_refuse_a_refusal_quoting_only_a_written_rule() -> None:
    bench, rule = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(generated.text()))
    home = bench.folder()
    bench.doc(os.path.join(home, claude_temp.CLAUDE_FOLDER), workspace_names.CLAUDE_MD, rule)
    problem = bench.refusal_of(refusing(quoted(rule)), home=home)
    assert problem == work_product_checks.WRITTEN_RULE.format(quote=rule)


def test_must_read_the_rules_of_the_workspace_it_is_handed() -> None:
    bench, rule = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(generated.text()))
    workspace = bench.folder()
    bench.doc(workspace, workspace_names.AGENTS_MD, rule)
    problem = bench.refusal_of(refusing(quoted(rule)), workspace=workspace)
    assert problem == work_product_checks.WRITTEN_RULE.format(quote=rule)


def test_must_refuse_a_refusal_quoting_words_nobody_wrote() -> None:
    bench, invented = Workbench(), words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench.said(human(generated.text()))
    problem = bench.refusal_of(refusing(quoted(invented)))
    assert problem == work_product_checks.NO_OPERATOR_MESSAGE.format(quote=invented)


def test_must_cut_the_quote_a_refusal_names_to_its_width() -> None:
    bench, invented = Workbench(), words(work_product_checks.QUOTE_WIDTH)
    bench.said(human(generated.text()))
    shown = invented[: work_product_checks.QUOTE_WIDTH]
    assert bench.refusal_of(refusing(quoted(invented))) == work_product_checks.NO_OPERATOR_MESSAGE.format(quote=shown)


def test_control_a_refusal_quoting_the_request_reads_no_rule() -> None:
    request = words(work_product_checks.REFUSAL_QUOTE_WORDS)
    bench, _newest = asked(request)
    problem = work_product_checks.refusal_basis_problem(
        refusing(quoted(request)), bench.bench.transcript, None, None, None, None, checks=bench.checks()
    )
    assert problem is None


def test_must_fail_closed_on_a_refusal_the_check_cannot_judge() -> None:
    bench = Workbench()
    bench.said(human(generated.text()))
    bench.refusal = OSError(generated.text())
    problem = bench.refusal_of(refusing(quoted(words(work_product_checks.REFUSAL_QUOTE_WORDS))))
    assert problem == work_product_checks.UNCHECKED.format(error=OSError.__name__)


def test_must_name_the_item_a_refusal_leaves_waiting() -> None:
    item = generated.text()
    assert work_product_checks.refusal_with_work_left(item) == work_product_checks.WORK_LEFT.format(item=item)


def test_control_no_workable_item_is_no_problem() -> None:
    assert work_product_checks.refusal_with_work_left(None) is None

from harness.shared import exit_codes, run_output, text_lines
from harness.testing import generated
from tests.fakes import FakeRun


def test_must_drop_a_blank_line_from_the_output_lines() -> None:
    first, last = generated.text(), generated.text()
    done = FakeRun(exit_codes.SUCCEEDED, text_lines.LINE_END.join([first, generated.blank(), last]))
    assert run_output.output_lines(done) == [first, last]


def test_control_a_line_opening_with_spaces_keeps_its_spaces() -> None:
    indented = generated.blank() + generated.text()
    assert run_output.output_lines(FakeRun(exit_codes.SUCCEEDED, indented + text_lines.LINE_END)) == [indented]


def test_control_no_output_is_no_lines() -> None:
    assert run_output.output_lines(FakeRun(exit_codes.SUCCEEDED, None)) == []


def test_must_report_the_error_text_when_there_is_one() -> None:
    error = generated.text()
    assert run_output.reported_text(FakeRun(exit_codes.FAILED, generated.text(), error)) == error


def test_must_report_the_output_when_the_error_is_blank() -> None:
    said = generated.text()
    assert run_output.reported_text(FakeRun(exit_codes.FAILED, said, generated.blank())) == said


def test_must_report_the_output_when_there_is_no_error() -> None:
    said = generated.text()
    assert run_output.reported_text(FakeRun(exit_codes.FAILED, said, None)) == said


def test_control_blank_output_and_error_report_nothing() -> None:
    assert run_output.reported_text(FakeRun(exit_codes.FAILED, generated.blank(), generated.blank())) is None

import functools

from harness.shared import judge_names


def every_call(_text: object) -> bool:
    return True


def no_call(_text: object) -> bool:
    return False


class Judge:
    def judged(self, _text: object) -> bool:
        return True


def test_must_name_a_partial_judge_by_the_function_it_wraps() -> None:
    assert judge_names.judge_name(functools.partial(every_call)) == judge_names.judge_name(every_call)


def test_must_name_a_bound_judge_by_its_function() -> None:
    assert judge_names.judge_name(Judge().judged) == judge_names.judge_name(Judge.judged)


def test_control_two_judges_get_two_names() -> None:
    assert judge_names.judge_name(every_call) != judge_names.judge_name(no_call)

import sys

from harness.adapters import console_io, file_io
from harness.entries import live_adapters
from harness.hooks import hook_timings, prompt_check
from harness.shared import claude_temp, python_args


def main() -> None:
    clock = hook_timings.Clock()
    adapters = clock.timed_adapters(live_adapters.live)
    prompts = prompt_check.process_prompts(adapters)
    text = sys.stdin.read()
    with clock.span(prompt_check.RESPOND_SPAN):
        output = prompt_check.respond(text, prompts, prompt_check.confiner(adapters))
    if output is not None:
        console_io.write_out(output)
    hook_timings.write(
        prompt_check.TIMINGS_HOOK,
        clock,
        prompt_check.timing_fields(text, output),
        root=claude_temp.account_root_of(adapters),
        files=file_io,
        record=adapters.record,
    )


if __name__ == python_args.SCRIPT_RUN_NAME:
    main()

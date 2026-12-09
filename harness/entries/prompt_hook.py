import sys

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import prompt_check


def main() -> None:
    adapters = live_adapters.live()
    prompts = prompt_check.process_prompts(adapters)
    output = prompt_check.respond(sys.stdin.read(), prompts, prompt_check.confiner(adapters))
    if output is not None:
        console_io.write_out(output)


if __name__ == "__main__":
    main()

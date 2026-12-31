import json
import os
import subprocess
from dataclasses import dataclass

from harness.hooks import signed_words
from harness.shared import env_names, harness_root, text_lines
from harness.testing import generated
from integration import checked_in


@dataclass(frozen=True)
class Signer:
    command: list[str]
    script: str

    def signed(self, words: str) -> Signature:
        script = os.path.join(harness_root.INTEGRATION_DATA, self.script)
        run = subprocess.run([*self.command, script, words], capture_output=True, encoding=text_lines.UTF8, check=True)
        return Signature(**json.loads(run.stdout))


@dataclass(frozen=True)
class Signature:
    modulus: str
    value: str

    def verifies(self, words: str) -> bool:
        key = signed_words.public_key({env_names.HARNESS_OPERATOR_PUBLIC_KEY: self.modulus})
        return key is not None and signed_words.verified(words, self.value, key)


SIGNER = Signer(**checked_in.module_data(__file__))


def test_must_verify_only_the_words_dotnet_signed() -> None:
    words = generated.text()
    signature = SIGNER.signed(words)
    assert (signature.verifies(words), signature.verifies(words + generated.text())) == (True, False)

import types

from harness.hooks import stop_check as check
from harness.shared import workspace_names
from harness.testing import generated

SLASH = "/"
ITEM_JOIN = ": "


def test_must_name_the_items_file_in_the_one_line_refusal() -> None:
    path = generated.lowercase_token() + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    item, repo = path + ITEM_JOIN + generated.text(), generated.repo_name()
    reason, tag = check.queued_open_refusal(types.SimpleNamespace(queued_open=[(repo, item)]))
    assert tag == check.QUEUED_OPEN_ITEM
    assert repo + SLASH + path in check.unearned_text(reason, None, generated.session_id())

from harness.testing import generated
from harness.transcripts import store, transcript_file

CHUNK = transcript_file.CHECK_BYTES + generated.count()
SELECTION_START = store.SELECTED.partition("{")[0] + store.LINE_PREFIX

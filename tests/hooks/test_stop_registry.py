import dataclasses
import json
import os
from typing import Any

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, process_liveness, session_home
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, dropped
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def home() -> str:
    return folder(word(), word())


def transcript_under(root: str) -> handle.Session:
    folder = os.path.join(root, claude_code_protocol.PROJECTS_FOLDER, word())
    return transcript_fixtures.placed(folder, word())


def registered(files: FakeFiles, root: str, entry: object) -> None:
    name = word() + session_home.JSON_SUFFIX
    files.write_text(os.path.join(root, claude_code_protocol.SESSIONS_FOLDER, name), json.dumps(entry))


def test_must_read_the_registry_beside_the_transcripts_projects_folder() -> None:
    files, root = FakeFiles(), home()
    entry = {claude_code_protocol.REGISTRY_SESSION_ID: word()}
    registered(files, root, entry)
    assert list(check.registered_sessions(transcript_under(root), files)) == [entry]


def test_control_a_registry_under_another_home_is_not_read() -> None:
    files = FakeFiles()
    registered(files, home(), {claude_code_protocol.REGISTRY_SESSION_ID: word()})
    assert list(check.registered_sessions(transcript_under(home()), files)) == []


@dataclasses.dataclass(frozen=True)
class State:
    opened: bool = True
    access_denied: bool = False
    created: int | None = None
    active: bool = True
    began: float | None = None


@dataclasses.dataclass
class World:
    root: str = dataclasses.field(default_factory=home)
    own: str = dataclasses.field(default_factory=word)
    domain: str = dataclasses.field(default_factory=word)
    files: FakeFiles = dataclasses.field(default_factory=FakeFiles)
    states: dict[int, State] = dataclasses.field(default_factory=dict)

    def __post_init__(self) -> None:
        self.enter(self.own)

    def enter(
        self, session: str, *, domain: str | None = None, pid: object = None, state: State | None = None
    ) -> dict[str, Any]:
        number = generated.number() if pid is None else pid
        entry = {
            claude_code_protocol.REGISTRY_SESSION_ID: session,
            claude_code_protocol.PID_DOMAIN: self.domain if domain is None else domain,
            claude_code_protocol.REGISTRY_PID: number,
            claude_code_protocol.REGISTRY_PROC_START: str(generated.number()),
            claude_code_protocol.REGISTRY_UPDATED_AT: generated.number(),
        }
        if isinstance(number, int):
            self.states[number] = State() if state is None else state
        registered(self.files, self.root, entry)
        return entry

    def transcript(self) -> handle.Session:
        project = os.path.join(self.root, claude_code_protocol.PROJECTS_FOLDER, word())
        return transcript_fixtures.placed(project, self.own)

    def peers(self) -> list[str]:
        reachable = check.Reachable(
            files=self.files,
            process_status=self.states.__getitem__,
            record=dropped,
            name_pattern=lambda: session_home.session_name_pattern(word()),
        )
        return [
            entry[claude_code_protocol.REGISTRY_SESSION_ID]
            for entry in check.reachable_peers(self.transcript(), reachable=reachable)
        ]


def test_must_reach_a_live_peer_on_this_machine() -> None:
    world = World()
    peer = word()
    world.enter(peer)
    assert world.peers() == [peer]


def test_control_a_peer_on_another_machine_is_not_reached() -> None:
    world = World()
    world.enter(word(), domain=word())
    assert world.peers() == []


def test_control_a_peer_whose_process_is_gone_is_not_reached() -> None:
    world = World()
    world.enter(word(), state=State(active=False))
    assert world.peers() == []


def test_control_a_session_with_no_registry_entry_of_its_own_reaches_no_peer() -> None:
    world = World()
    world.files = FakeFiles()
    world.enter(word())
    assert world.peers() == []


def test_control_an_entry_whose_pid_is_no_number_is_not_reached() -> None:
    world = World()
    world.enter(word(), pid=str(generated.number()))
    assert world.peers() == []


def reached_when_begun(late_by: float) -> bool:
    world, peer = World(), word()
    entry = world.enter(peer)
    written = process_liveness.written_at(entry[claude_code_protocol.REGISTRY_UPDATED_AT])
    assert written is not None
    world.states[entry[claude_code_protocol.REGISTRY_PID]] = State(began=written + late_by)
    return world.peers() == [peer]


def test_must_not_reach_a_peer_whose_pid_began_after_its_entry_was_written() -> None:
    assert reached_when_begun(process_liveness.START_RESOLUTION_SECONDS + generated.number()) is False


def test_control_a_peer_whose_process_began_before_its_entry_was_written_is_reached() -> None:
    assert reached_when_begun(-generated.number()) is True


def test_must_judge_a_peer_by_the_start_time_it_registered() -> None:
    world = World()
    entry = world.enter(word())
    world.states[entry[claude_code_protocol.REGISTRY_PID]] = State(
        created=int(entry[claude_code_protocol.REGISTRY_PROC_START]) + generated.number()
    )
    assert world.peers() == []

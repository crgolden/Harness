from harness import ports


def runs(state: ports.ProcessState, started: object) -> bool:
    if not state.opened:
        return state.access_denied
    if started is not None and state.created is not None and str(state.created) != str(started):
        return False
    return state.active

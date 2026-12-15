import json

from harness.shared import workspace_repos


def fleet_manifest(*names: str) -> str:
    return json.dumps({workspace_repos.REPOS_KEY: [{workspace_repos.NAME_KEY: name} for name in names]})

from urllib.parse import quote

from secondshift.config.constants import GITHUB_BASE_URL


def blob_url(repository: str, revision: str, path: str) -> str:
    return f"{GITHUB_BASE_URL}/{repository}/blob/{revision}/{quote(path)}"


def pull_request_url(repository: str, number: int) -> str:
    return f"{GITHUB_BASE_URL}/{repository}/pull/{number}"

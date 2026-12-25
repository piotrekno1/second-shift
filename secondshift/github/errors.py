class GitHubError(ValueError):
    """A GitHub step failed. The message never contains a credential."""


class GitHubRateLimited(GitHubError):
    """GitHub asks to wait before the next request."""

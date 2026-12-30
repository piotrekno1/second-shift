"""Names the runs app shares between its modules and with other apps."""

from enum import StrEnum

EXECUTE_RUN_WORKFLOW = "secondshift.execute_run"
SCHEDULED_JOB_WORKFLOW = "secondshift.scheduled_job"
RETRY_NOTIFICATION_WORKFLOW = "secondshift.retry_notification"
RETRY_PULL_REQUEST_WORKFLOW = "secondshift.retry_pull_request"
RETRY_ISSUES_WORKFLOW = "secondshift.retry_issues"
RETRY_HAND_BACK_WORKFLOW = "secondshift.retry_hand_back"
RETRY_COMMENT_WORKFLOW = "secondshift.retry_comment"
CHECK_AGENT_LOGIN_WORKFLOW = "secondshift.check_agent_login"

# Run event metadata keys. A subscription agent's progress is one event, kept
# up to date and left out of the timeline. A workspace tool call's event names
# its command call, so a retried step records it once.
AGENT_PROGRESS = "agent_progress"
COMMAND_CALL = "command_call"
# A connection tool call's event names the tool and, when it failed or was
# refused, a reason that is safe to show.
EVENT_TOOL = "tool"
EVENT_REASON = "reason"
EVENT_CONNECTION = "connection_id"
# Set when a rule or the tool's schema stopped the call before the service saw it.
EVENT_NOT_SENT = "not_sent"
# A workspace command the sandbox image lacks, by program name. Empty when a
# shell line ran it, since only the shell knows which program it was.
MISSING_COMMAND = "missing_command"
# How long a tool call or command took, and the size of a tool's result.
# Numbers only: events never hold arguments, output or results.
EVENT_DURATION = "duration_ms"
# A sandbox command's line, and the end of its output when it failed. Redacted
# and capped, and kept only while the server records commands.
EVENT_COMMAND_LINE = "command_line"
EVENT_OUTPUT_TAIL = "output_tail"
# Why a connection tool call failed, as a connections FailureKind, and the
# service's own error text, redacted and capped. The text is kept only while
# the server records step details.
EVENT_FAILURE_KIND = "failure_kind"
EVENT_REMOTE_REASON = "remote_reason"
EVENT_RESULT_BYTES = "result_bytes"
# Set on the event that opens a phase. Later events belong to it until the
# next one opens.
EVENT_PHASE = "phase"


class RunPhase(StrEnum):
    """A part of a run's timeline."""

    SETUP = "setup"
    AGENT = "agent"
    DELIVERY = "delivery"


class RunStart(StrEnum):
    """What started a run."""

    SCHEDULE = "schedule"
    MANUAL = "manual"
    WEBHOOK = "webhook"
    GITHUB_PULL_REQUEST = "github_pull_request"
    MCP = "mcp"


class RunSandbox(StrEnum):
    """What a run records as its sandbox."""

    PENDING = "pending-runner-service"
    ISOLATED_RUNNER = "isolated-runner"

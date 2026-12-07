from datetime import date

from pydantic import BaseModel, ConfigDict


class UsageTotals(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    installs: int = 0
    active_installs: int = 0
    sessions: int = 0
    active_sessions: int = 0
    mcp_tool_calls: int = 0
    mcp_error_calls: int = 0
    mcp_error_rate: float = 0.0
    cli_commands: int = 0


class DailyUsage(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    day: date
    installs: int = 0
    active_installs: int = 0
    sessions: int = 0
    active_sessions: int = 0
    mcp_calls: int = 0
    mcp_errors: int = 0
    cli_commands: int = 0


class Overview(BaseModel):
    current: UsageTotals
    previous: UsageTotals
    daily: list[DailyUsage]


class ToolError(BaseModel):
    error_code: str
    count: int


class McpToolUsage(BaseModel):
    tool: str
    total_calls: int
    ok_calls: int
    error_calls: int
    error_rate: float
    errors: list[ToolError]


class CliCommandUsage(BaseModel):
    command: str
    total_runs: int
    ok_runs: int
    error_runs: int
    success_rate: float


class EndReasonCount(BaseModel):
    reason: str
    sessions: int


class ClientSessions(BaseModel):
    mcp_client: str | None
    connected_sessions: int
    active_sessions: int
    ended_sessions: int
    end_reasons: list[EndReasonCount]


class EnvironmentBucket[T: (str, bool)](BaseModel):
    value: T
    unique_installs: int
    event_count: int


class Environment(BaseModel):
    plott_versions: list[EnvironmentBucket[str]]
    mcp_clients: list[EnvironmentBucket[str]]
    os: list[EnvironmentBucket[str]]
    arch: list[EnvironmentBucket[str]]
    node_versions: list[EnvironmentBucket[str]]
    ci: list[EnvironmentBucket[bool]]


class RejectionCount(BaseModel):
    reason: str
    count: int


class DailyIngest(BaseModel):
    day: date
    accepted: int
    rejected: int


class IngestHealth(BaseModel):
    accepted_events: int
    rejected_events: int
    rejection_rate: float
    duplicate_batches: int
    late_batches: int
    sessions_with_missing_batches: int
    reasons: list[RejectionCount]
    daily: list[DailyIngest]

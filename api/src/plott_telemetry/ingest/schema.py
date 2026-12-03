import re
from dataclasses import dataclass
from typing import Literal, TypedDict, get_args

TOOLS = frozenset(
    {
        "batch_design",
        "batch_get",
        "check_document",
        "close_document",
        "create_document",
        "export_document",
        "get_editor_state",
        "get_layout",
        "get_screenshot",
        "get_selection",
        "get_variables",
        "import_document",
        "list_components",
        "list_fonts",
        "open_document",
        "read_guide",
        "save_document",
        "other",
    }
)
COMMANDS = frozenset(
    {"mcp", "open", "new", "import", "boards", "export", "check", "telemetry", "other"}
)
ERRORS = frozenset(
    {
        "document_not_open",
        "incompatible_server",
        "file_exists",
        "file_missing",
        "not_owned",
        "unsaved_changes",
        "invalid_arguments",
        "batch_rejected",
        "other",
    }
)
MCP_CLIENTS = frozenset(
    {
        "claude-code",
        "claude-desktop",
        "codex",
        "cursor",
        "vscode",
        "windsurf",
        "gemini-cli",
        "opencode",
        "antigravity",
        "openbot",
        "other",
    }
)
SURFACES = frozenset({"mcp", "cli"})
END_REASONS = frozenset({"stdin", "sigint", "sigterm", "sighup", "parent_gone", "error", "other"})
OS_NAMES = frozenset(
    {"darwin", "linux", "win32", "freebsd", "openbsd", "sunos", "aix", "android", "other"}
)
ARCH_NAMES = frozenset(
    {
        "arm64",
        "x64",
        "ia32",
        "arm",
        "ppc",
        "ppc64",
        "s390",
        "s390x",
        "riscv64",
        "mips",
        "mipsel",
        "loong64",
        "other",
    }
)

RejectionReason = Literal[
    "invalid_content_type",
    "too_large",
    "malformed_json",
    "unknown_schema",
    "invalid_envelope",
    "too_many_events",
    "duplicate_batch",
    "not_an_object",
    "unknown_type",
    "invalid_surface",
    "invalid_tool",
    "invalid_command",
    "invalid_ok",
    "invalid_error",
    "invalid_count",
    "invalid_reason",
]
REJECTION_REASONS = frozenset(get_args(RejectionReason))

HEX_ID = re.compile(r"[0-9a-fA-F]{64}")
PLOTT_VERSION = re.compile(
    r"\d{1,3}\.\d{1,3}\.\d{1,3}(?:-[0-9A-Za-z.-]{1,16})?(?:\+[0-9A-Za-z.-]{1,16})?",
    re.ASCII,
)
NODE_VERSION = re.compile(r"\d{1,3}\.\d{1,3}", re.ASCII)
MCP_CLIENT_VERSION = re.compile(r"\d{1,4}\.\d{1,4}", re.ASCII)


class BatchFields(TypedDict):
    schema_version: int
    install_id: str
    session_id: str
    plott_version: str
    node_version: str
    os: str
    arch: str
    ci: bool
    mcp_client: str | None
    mcp_client_version: str | None


class Delivery(TypedDict):
    batch_id: str
    seq: int | None
    age_hours: int | None


@dataclass(frozen=True)
class Event:
    event_type: Literal["session.start", "mcp.tool", "cli.command", "session.end"]
    surface: str | None = None
    tool: str | None = None
    command: str | None = None
    ok: bool | None = None
    error_code: str | None = None
    count: int = 1


def _int_in_range(value: object, maximum: int) -> int | None:
    return value if type(value) is int and 0 <= value <= maximum else None


def validate_envelope(
    payload: object,
) -> tuple[BatchFields, Delivery | None, list[object]] | RejectionReason:
    if not isinstance(payload, dict):
        return "invalid_envelope"
    schema = payload.get("schema")
    if type(schema) is not int or schema != 1:
        return "unknown_schema"

    install_id = payload.get("installId")
    session_id = payload.get("sessionId")
    if not isinstance(install_id, str) or not HEX_ID.fullmatch(install_id):
        return "invalid_envelope"
    if not isinstance(session_id, str) or not HEX_ID.fullmatch(session_id):
        return "invalid_envelope"
    delivery = None
    if "batchId" in payload:
        batch_id = payload["batchId"]
        if not isinstance(batch_id, str) or not HEX_ID.fullmatch(batch_id):
            return "invalid_envelope"
        delivery = Delivery(
            batch_id=batch_id.lower(),
            seq=_int_in_range(payload.get("seq"), 1_000_000),
            age_hours=_int_in_range(payload.get("ageHours"), 168),
        )

    context = payload.get("context")
    if not isinstance(context, dict):
        return "invalid_envelope"
    plott = context.get("plott")
    node = context.get("node")
    os = context.get("os")
    arch = context.get("arch")
    ci = context.get("ci")
    mcp_client = context.get("mcpClient")
    mcp_client_version = context.get("mcpClientVersion")
    if not isinstance(plott, str) or not isinstance(node, str) or not isinstance(ci, bool):
        return "invalid_envelope"
    if not isinstance(os, str) or not os or not isinstance(arch, str) or not arch:
        return "invalid_envelope"
    if mcp_client is not None:
        if not isinstance(mcp_client, str) or not mcp_client:
            return "invalid_envelope"
        if mcp_client not in MCP_CLIENTS:
            mcp_client = "other"

    events = payload.get("events")
    if not isinstance(events, list) or not events:
        return "invalid_envelope"
    if len(events) > 200:
        return "too_many_events"

    fields = BatchFields(
        schema_version=schema,
        install_id=install_id.lower(),
        session_id=session_id.lower(),
        plott_version=plott.partition("+")[0][:32] if PLOTT_VERSION.fullmatch(plott) else "other",
        node_version=node if NODE_VERSION.fullmatch(node) else "other",
        os=os if os in OS_NAMES else "other",
        arch=arch if arch in ARCH_NAMES else "other",
        ci=ci,
        mcp_client=mcp_client,
        mcp_client_version=(
            mcp_client_version
            if isinstance(mcp_client_version, str)
            and MCP_CLIENT_VERSION.fullmatch(mcp_client_version)
            else None
        ),
    )
    return fields, delivery, events


def validate_event(event: object) -> Event | RejectionReason:
    if not isinstance(event, dict):
        return "not_an_object"

    match event.get("type"):
        case "session.start":
            surface = event.get("surface")
            if not isinstance(surface, str) or surface not in SURFACES:
                return "invalid_surface"
            return Event("session.start", surface=surface)
        case "mcp.tool":
            tool = event.get("tool")
            ok = event.get("ok")
            count = event.get("count")
            error = event.get("error")
            if not isinstance(tool, str) or tool not in TOOLS:
                return "invalid_tool"
            if not isinstance(ok, bool):
                return "invalid_ok"
            if type(count) is not int or not 1 <= count <= 100_000:
                return "invalid_count"
            if ok:
                if error is not None:
                    return "invalid_error"
            elif not isinstance(error, str) or error not in ERRORS:
                return "invalid_error"
            return Event("mcp.tool", tool=tool, ok=ok, count=count, error_code=error)
        case "cli.command":
            command = event.get("command")
            ok = event.get("ok")
            if not isinstance(command, str) or command not in COMMANDS:
                return "invalid_command"
            if not isinstance(ok, bool):
                return "invalid_ok"
            return Event("cli.command", command=command, ok=ok)
        case "session.end":
            reason = event.get("reason")
            if not isinstance(reason, str) or reason not in END_REASONS:
                return "invalid_reason"
            return Event("session.end", error_code=reason)
        case _:
            return "unknown_type"

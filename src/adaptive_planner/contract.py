"""The template project contract (section 16.2), defined once.

Used by `verify-template` and by the generator. `render_contract()` produces the
human-readable form from the same data, so the two cannot drift.
"""

import json
from dataclasses import dataclass
from pathlib import PurePosixPath

from adaptive_planner.providers import ADAPTERS
from adaptive_planner.providers.base import Adapter
from adaptive_planner.schemas import Provider

SPEC_VERSION = 1  # the only spec_version this app writes and templates accept
MANIFEST_FILENAME = "template.yaml"
STUB_MARKER = (
    "NOT_IMPLEMENTED"  # module constant in generated tool stubs; run.py warns on it
)
CONTRACT_TESTS_DIRNAME = "contract_tests"
SPECS_DIRNAME = "specs"
RUN_INPUT_FILENAME = "input.json"  # a run folder: the entry input as a JSON mapping
RUN_OUTPUT_FILENAME = "output.txt"  # a run folder: the text a run printed
CONTRACT_FILENAME = "contract.json"  # the contract as data, for the contract tests
EXPECTATIONS_FILENAME = "expectations.yaml"
# Environment variables the contract tests read (set by verify-template).
ENV_TEMPLATE_DIR = "TEMPLATE_DIR"
ENV_SPECS_DIR = "CONTRACT_SPECS_DIR"
# Directories never walked when checking a template.
IGNORED_DIRS = frozenset(
    {".venv", ".git", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
)
# Values shorter than this are too generic to count as "content copied from a spec".
MIN_SPEC_CONTENT_CHARS = 4

# Variable names a template's Settings must read; they equal the host app's names.
RUNTIME_VARIABLES = (
    "SPEC_PATH",
    "REQUEST_TIMEOUT_SECONDS",
    "AGENT_MAX_REQUESTS",
    "DEFAULT_MAX_OUTPUT_TOKENS",
    "EVAL_REPETITIONS",
    "EVAL_PASS_THRESHOLD",
    "EVAL_JUDGE_PROVIDER",
    "EVAL_JUDGE_MODEL_ID",
    "RUNS_DIRNAME",
    "EVAL_RESULTS_FILENAME",
    "OTEL_TRACES_FILENAME",
    "OTEL_CAPTURE_CONTENT",
)

# What a generated project's process may inherit from the host (names only). The child gets
# NO other variable: credentials of providers the spec does not use never reach it.
BASE_ENV_NAMES = frozenset(
    {
        "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "USERPROFILE", "HOME",
        "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR", "LANG",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    }
)  # fmt: skip
BASE_ENV_PREFIXES = ("UV_",)  # uv's own settings (cache, index, ...)
# Identity-based credentials that are not simple settings. Variable names verified in the
# official docs: Azure Identity EnvironmentCredential (learn.microsoft.com), Google ADC
# (docs.cloud.google.com), AWS SDK profile selection (docs.aws.amazon.com). They are passed
# through from the host environment only when a spec uses that provider.
AMBIENT_CREDENTIAL_NAMES: dict[Provider, tuple[str, ...]] = {
    Provider.foundry: (
        "AZURE_CLIENT_ID",
        "AZURE_TENANT_ID",
        "AZURE_CLIENT_SECRET",
        "AZURE_CLIENT_CERTIFICATE_PATH",
    ),
    Provider.vertex: ("GOOGLE_APPLICATION_CREDENTIALS",),
    Provider.bedrock: ("AWS_PROFILE",),
}

# Dev tools every template may declare (everything else must be in the policy lists).
DEV_DEPENDENCIES = frozenset(
    {"pytest", "pytest-asyncio", "ruff", "mypy", "types-pyyaml"}
)


@dataclass(frozen=True)
class Function:
    name: str
    params: tuple[str, ...] | None  # None: existence only


MODULES: dict[str, tuple[Function, ...]] = {
    "settings": (
        Function("load_settings", ()),
        Function("require_credentials", ("settings", "providers")),
    ),
    "spec_model": (Function("load_spec", ("path",)),),
    "tool_loader": (Function("resolve_tools", ("spec",)),),
    "providers": (
        Function("make_model", ("settings", "provider", "model_id")),
        Function("supported_providers", ()),
    ),
    "agents": (
        Function("build_agent", ("spec", "settings", "tools")),
        Function("run_topology", ("spec", "user_input")),
    ),
    "telemetry": (Function("capture_spans", None), Function("dump_spans", None)),
    "evaluation": (
        Function("evaluate", ("spec", "cases")),
        Function("write_eval_report", ("report", "path")),
    ),
}

TOP_LEVEL_FILES = frozenset(
    {
        "README.md",
        "pyproject.toml",
        "uv.lock",
        ".python-version",
        ".gitignore",
        ".env.example",
        MANIFEST_FILENAME,
        "run.py",
        "eval.py",
    }
)
REQUIRED_TOP_LEVEL = TOP_LEVEL_FILES - {
    MANIFEST_FILENAME
}  # written only after verification


def credential_variables(
    adapters: dict[Provider, Adapter] = ADAPTERS,
) -> dict[Provider, tuple[str, ...]]:
    """Credential variable names per provider, from the provider adapters."""
    return {
        p: tuple(n.upper() for n in a.credential_settings) for p, a in adapters.items()
    }


def required_files(package: str) -> list[str]:
    """Files that must exist, as POSIX paths relative to the template root."""
    modules = [f"src/{package}/{name}.py" for name in MODULES]
    return sorted(
        [
            *REQUIRED_TOP_LEVEL,
            f"src/{package}/__init__.py",
            *modules,
            "tools/__init__.py",
        ]
    )


def is_allowed_path(relative: str, package: str) -> bool:
    """True if a file path (POSIX, relative to the template root) may exist in a template."""
    path = PurePosixPath(relative)
    parts = path.parts
    if relative in TOP_LEVEL_FILES or relative == "tools/__init__.py":
        return True
    if parts[:2] == ("src", package):
        return path.suffix == ".py" or path.name == "py.typed"
    return parts[:1] == ("tests",) and path.suffix == ".py"


def render_contract(package: str = "<project_pkg>") -> str:
    """The human-readable contract (what section 16.2 shows), generated from the data."""
    lines = [
        "Template files (required):",
        *[f"  {f}" for f in required_files(package)],
        "",
    ]
    lines.append("Binding functions:")
    for module, functions in MODULES.items():
        for fn in functions:
            args = "..." if fn.params is None else ", ".join(fn.params)
            lines.append(f"  src/{package}/{module}.py: {fn.name}({args})")
    lines += [
        "",
        "Runtime variables: " + ", ".join(RUNTIME_VARIABLES),
        "Credential variables:",
    ]
    for provider, names in credential_variables().items():
        lines.append(f"  {provider.value}: {', '.join(names)}")
    lines.append(f"Spec version: {SPEC_VERSION}; manifest file: {MANIFEST_FILENAME}")
    return "\n".join(lines)


def contract_json() -> str:
    """The contract as JSON (committed as contract_tests/contract.json; a test keeps it in sync)."""
    data = {
        "spec_version": SPEC_VERSION,
        "stub_marker": STUB_MARKER,
        "runtime_variables": list(RUNTIME_VARIABLES),
        "credential_variables": {
            p.value: list(v) for p, v in credential_variables().items()
        },
        "modules": {
            module: [
                {
                    "name": fn.name,
                    "params": None if fn.params is None else list(fn.params),
                }
                for fn in functions
            ]
            for module, functions in MODULES.items()
        },
    }
    return json.dumps(data, indent=2, sort_keys=True) + "\n"

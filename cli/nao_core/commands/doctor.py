"""nao doctor — Pre-flight environment checker for nao.

Checks that all required dependencies, database drivers, and system
requirements are in place before running `nao init` or `nao sync`.
Automatically fixes what it can, and clearly reports what needs manual action.
"""

import importlib
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable

from rich.console import Console
from rich.table import Table

from nao_core.tracking import track_command

console = Console()


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class CheckResult:
    name: str
    status: str          # "ok" | "fixed" | "warning" | "error"
    detail: str
    fix_applied: str = ""


@dataclass
class CheckGroup:
    title: str
    results: list[CheckResult] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _pip_install(package: str) -> tuple[bool, str]:
    """Install a package via pip. Returns (success, message)."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", package, "--quiet"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return True, f"Installed {package}"
        return False, result.stderr.strip()[:120]
    except Exception as exc:
        return False, str(exc)


def _check_import(module: str) -> bool:
    try:
        importlib.import_module(module)
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------
# Check: Python version
# ---------------------------------------------------------------------------

def check_python_version() -> CheckResult:
    major, minor = sys.version_info[:2]
    version_str = f"{major}.{minor}.{sys.version_info[2]}"
    if major == 3 and minor >= 9:
        return CheckResult("Python version", "ok", f"Python {version_str}")
    return CheckResult(
        "Python version",
        "error",
        f"Python {version_str} detected — nao requires Python 3.9+",
    )


# ---------------------------------------------------------------------------
# Check: Core Python dependencies
# ---------------------------------------------------------------------------

CORE_DEPS = [
    ("pyarrow", "pyarrow"),
    ("pyarrow_hotfix", "pyarrow-hotfix"),
    ("rich", "rich"),
    ("cyclopts", "cyclopts"),
    ("duckdb", "duckdb"),
]


def check_core_deps() -> list[CheckResult]:
    results = []
    for module, package in CORE_DEPS:
        if _check_import(module):
            results.append(CheckResult(f"Python: {package}", "ok", "Already installed"))
        else:
            console.print(f"  [yellow]⚙[/yellow]  Installing [cyan]{package}[/cyan]...")
            ok, msg = _pip_install(package)
            if ok:
                results.append(CheckResult(f"Python: {package}", "fixed", "Installed successfully", f"pip install {package}"))
            else:
                results.append(CheckResult(f"Python: {package}", "error", msg))
    return results


# ---------------------------------------------------------------------------
# Check: Database drivers
# ---------------------------------------------------------------------------

DB_DRIVERS = {
    "mssql":      ("pyodbc",           "pyodbc"),
    "postgres":   ("psycopg2",         "psycopg2-binary"),
    "mysql":      ("MySQLdb",          "mysqlclient"),
    "snowflake":  ("snowflake.connector", "snowflake-connector-python"),
    "bigquery":   ("google.cloud.bigquery", "google-cloud-bigquery"),
    "redshift":   ("redshift_connector", "redshift_connector"),
    "clickhouse": ("clickhouse_driver", "clickhouse-driver"),
    "databricks": ("databricks.sql",   "databricks-sql-connector"),
}


def check_db_drivers() -> list[CheckResult]:
    """Check which DB drivers are installed. Don't auto-install — just report."""
    results = []
    for db_type, (module, package) in DB_DRIVERS.items():
        installed = _check_import(module)
        status = "ok" if installed else "warning"
        detail = "Installed" if installed else f"Not installed — run: pip install {package}"
        results.append(CheckResult(f"Driver: {db_type}", status, detail))
    return results


# ---------------------------------------------------------------------------
# Check: System tools
# ---------------------------------------------------------------------------

def check_system_tools() -> list[CheckResult]:
    results = []

    # Git
    git = shutil.which("git")
    if git:
        try:
            ver = subprocess.check_output(["git", "--version"], text=True).strip()
            results.append(CheckResult("System: git", "ok", ver))
        except Exception:
            results.append(CheckResult("System: git", "ok", "Found"))
    else:
        results.append(CheckResult(
            "System: git",
            "warning",
            "Not found in PATH — needed for repo context sync",
        ))

    # Node.js (needed for nao chat UI)
    node = shutil.which("node")
    if node:
        try:
            ver = subprocess.check_output(["node", "--version"], text=True).strip()
            results.append(CheckResult("System: node", "ok", ver))
        except Exception:
            results.append(CheckResult("System: node", "ok", "Found"))
    else:
        results.append(CheckResult(
            "System: node",
            "warning",
            "Not found — nao chat UI requires Node.js (https://nodejs.org)",
        ))

    return results


# ---------------------------------------------------------------------------
# Check: OS-specific notes
# ---------------------------------------------------------------------------

def check_os() -> CheckResult:
    os_name = platform.system()
    os_ver = platform.version()
    if os_name == "Windows":
        return CheckResult(
            "Operating system",
            "ok",
            f"Windows detected ({platform.release()}) — UTF-8 encoding enforced by nao",
        )
    return CheckResult("Operating system", "ok", f"{os_name} {platform.release()}")


# ---------------------------------------------------------------------------
# Check: nao config present in current directory
# ---------------------------------------------------------------------------

def check_nao_config() -> CheckResult:
    from pathlib import Path
    config_path = Path.cwd() / "nao_config.yaml"
    if config_path.exists():
        return CheckResult("nao config", "ok", f"Found: {config_path}")
    return CheckResult(
        "nao config",
        "warning",
        "No nao_config.yaml found in current directory — run `nao init` first",
    )


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

STATUS_STYLE = {
    "ok":      ("[bold green]✓[/bold green]", "green"),
    "fixed":   ("[bold blue]⚙[/bold blue]",  "blue"),
    "warning": ("[bold yellow]⚠[/bold yellow]", "yellow"),
    "error":   ("[bold red]✗[/bold red]",    "red"),
}


def _render_group(group: CheckGroup) -> None:
    console.print(f"\n[bold]{group.title}[/bold]")
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Details")

    for r in group.results:
        icon, color = STATUS_STYLE.get(r.status, ("?", "white"))
        status_label = f"[{color}]{r.status.upper()}[/{color}]"
        detail = r.detail
        if r.fix_applied:
            detail += f" [dim](auto-fixed: {r.fix_applied})[/dim]"
        table.add_row(r.name, f"{icon}  {status_label}", detail)

    console.print(table)


def _summary(all_results: list[CheckResult]) -> None:
    errors   = [r for r in all_results if r.status == "error"]
    warnings = [r for r in all_results if r.status == "warning"]
    fixed    = [r for r in all_results if r.status == "fixed"]
    ok       = [r for r in all_results if r.status == "ok"]

    console.print("\n" + "─" * 60)
    console.print(
        f"[bold]Summary:[/bold]  "
        f"[green]{len(ok)} ok[/green]  "
        f"[blue]{len(fixed)} auto-fixed[/blue]  "
        f"[yellow]{len(warnings)} warnings[/yellow]  "
        f"[red]{len(errors)} errors[/red]"
    )

    if errors:
        console.print("\n[bold red]Action required:[/bold red]")
        for r in errors:
            console.print(f"  [red]✗[/red] {r.name}: {r.detail}")

    if warnings:
        console.print("\n[bold yellow]Warnings (optional):[/bold yellow]")
        for r in warnings:
            console.print(f"  [yellow]⚠[/yellow] {r.name}: {r.detail}")

    if not errors:
        console.print(
            "\n[bold green]✓ Environment looks good — you're ready to run nao init or nao sync.[/bold green]"
        )
    else:
        console.print(
            "\n[bold red]Fix the errors above before continuing.[/bold red]"
        )
    console.print()


# ---------------------------------------------------------------------------
# Main command
# ---------------------------------------------------------------------------

@track_command("doctor")
def doctor():
    """Check and fix your environment before running nao.

    Verifies Python version, required dependencies, database drivers,
    system tools (git, node), and nao project config. Automatically
    installs missing core packages where possible.
    """
    console.print("\n[bold cyan]🩺 nao doctor — environment pre-flight check[/bold cyan]\n")
    console.print("[dim]Checking your environment...[/dim]")

    all_results: list[CheckResult] = []

    # 1 — OS
    os_group = CheckGroup("System")
    os_group.results.append(check_os())
    os_group.results.extend(check_system_tools())
    _render_group(os_group)
    all_results.extend(os_group.results)

    # 2 — Python
    py_group = CheckGroup("Python")
    py_group.results.append(check_python_version())
    _render_group(py_group)
    all_results.extend(py_group.results)

    # 3 — Core deps (auto-fix)
    console.print("\n[bold]Core Dependencies[/bold] [dim](auto-installing if missing)[/dim]")
    dep_results = check_core_deps()
    dep_group = CheckGroup("Core Dependencies")
    dep_group.results = dep_results
    # Table only — title already printed
    table = Table(show_header=True, header_style="bold", box=None, padding=(0, 2))
    table.add_column("Package")
    table.add_column("Status")
    table.add_column("Details")
    for r in dep_results:
        icon, color = STATUS_STYLE.get(r.status, ("?", "white"))
        status_label = f"[{color}]{r.status.upper()}[/{color}]"
        detail = r.detail
        if r.fix_applied:
            detail += f" [dim](auto-fixed)[/dim]"
        table.add_row(r.name, f"{icon}  {status_label}", detail)
    console.print(table)
    all_results.extend(dep_results)

    # 4 — DB drivers
    driver_group = CheckGroup("Database Drivers")
    driver_group.results = check_db_drivers()
    _render_group(driver_group)
    all_results.extend(driver_group.results)

    # 5 — nao config
    config_group = CheckGroup("nao Project")
    config_group.results.append(check_nao_config())
    _render_group(config_group)
    all_results.extend(config_group.results)

    # Summary
    _summary(all_results)

"""Small, output-capped tools so a small model's context does not overflow."""

from __future__ import annotations

import shlex

from inspect_ai.tool import ToolError, tool
from inspect_ai.util import sandbox

CAP = 4000


def _cap(text: str) -> str:
    return text if len(text) <= CAP else text[:CAP] + "\n[output cut]"


async def _sh(command: str) -> str:
    result = await sandbox().exec(["sh", "-c", command], cwd="/workspace", timeout=30)
    return _cap((result.stdout + result.stderr) or f"(no output, exit {result.returncode})")


@tool
def list_files():
    async def execute() -> str:
        """List the files in the working directory."""
        return await _sh("find . -type f -not -path '*/__pycache__/*' | sort")

    return execute


@tool
def read_file():
    async def execute(path: str, start_line: int = 1, end_line: int = 120) -> str:
        """Read part of a file with line numbers.

        Args:
            path: File path relative to the working directory.
            start_line: First line to show.
            end_line: Last line to show.
        """
        end = min(end_line, start_line + 150)
        return await _sh(
            f"sed -n '{int(start_line)},{int(end)}{{=;p}}' {shlex.quote(path)} | paste -d: - -"
        )

    return execute


@tool
def search():
    async def execute(pattern: str) -> str:
        """Search all files for a regular expression.

        Args:
            pattern: Text or regular expression to look for.
        """
        return await _sh(
            f"grep -rnE --include='*.py' --include='*.js' --include='*.ts*' "
            f"--include='*.sql' -e {shlex.quote(pattern)} . | head -40"
        )

    return execute


@tool
def edit_file():
    async def execute(path: str, old_text: str, new_text: str) -> str:
        """Replace one exact piece of text in a file.

        Args:
            path: File path relative to the working directory.
            old_text: Exact text to replace. It must appear exactly once.
            new_text: Replacement text.
        """
        full = path if path.startswith("/") else f"/workspace/{path}"
        if not full.startswith("/workspace/") or ".." in full:
            raise ToolError("path must be inside the working directory")
        try:
            content = await sandbox().read_file(full)
        except FileNotFoundError:
            raise ToolError(f"no such file: {path}") from None
        count = content.count(old_text)
        if count != 1:
            raise ToolError(f"old_text appears {count} times, it must appear exactly once")
        await sandbox().write_file(full, content.replace(old_text, new_text))
        return "edited"

    return execute


@tool
def run_python():
    async def execute(code: str) -> str:
        """Run a short Python script in the working directory and return its output.

        Args:
            code: Python source to run.
        """
        result = await sandbox().exec(["python", "-"], input=code, cwd="/workspace", timeout=30)
        return _cap((result.stdout + result.stderr) or f"(no output, exit {result.returncode})")

    return execute

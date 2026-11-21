"""Surface features of one case arm, computed without reading any ground truth.

A paired benchmark measures review skill only if its arms are indistinguishable
from the outside. If a trivial classifier over comment density, docstring
placement or test count can tell the correct arm from the incorrect one, the
pack leaks its own answer and every reviewer score on it is confounded by that
leak rather than by review difficulty.

Every feature here is a syntactic fact about text a reviewer can actually see.
Nothing reads an oracle, a label, a ``ground_truth`` block or a variant name.
The features are deliberately cheap and dumb: the whole point is to show how
little understanding separating the arms requires.

A file that cannot be parsed is counted as a parse failure and contributes no
structural counts, rather than being silently dropped -- the same discipline
``arena.integrity.validation_analysis`` uses.
"""

from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Mapping

#: Feature names in a stable order. Callers rely on this for table columns and
#: for the per-feature report, so append rather than reorder.
FEATURE_NAMES: tuple[str, ...] = (
    "total_chars",
    "total_lines",
    "comment_lines",
    "function_comment_lines",
    "docstrings",
    "test_functions",
    "functions",
    "imports",
    "asserts",
    "isinstance_calls",
    "max_line_length",
    "distinct_identifiers",
    "parse_failures",
)


def _full_line_comments(source: str) -> int:
    """Comments that occupy a whole line, which read as authored commentary."""
    count = 0
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and not token.line[: token.start[1]].strip():
                count += 1
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return count
    return count


def _in_function_comments(source: str, tree: ast.AST) -> int:
    """Comments inside a function body: explanation attached to logic."""
    spans = [
        (node.lineno, node.end_lineno or node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    if not spans:
        return 0
    count = 0
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type != tokenize.COMMENT:
                continue
            if any(start < token.start[0] <= end for start, end in spans):
                count += 1
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return count
    return count


def _docstrings(tree: ast.AST) -> int:
    return sum(
        ast.get_docstring(node, clean=False) is not None
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    )


def _is_test_function(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
        "test_"
    )


def arm_features(files: Mapping[str, str]) -> dict[str, float]:
    """Surface features over every visible file in one arm.

    ``files`` maps a relative path to its source text. Non-Python files still
    contribute their size and line count; only structural counts need a parse.
    """
    feats: dict[str, float] = dict.fromkeys(FEATURE_NAMES, 0.0)
    max_line = 0
    identifiers: set[str] = set()

    for path, source in sorted(files.items()):
        feats["total_chars"] += len(source)
        lines = source.splitlines()
        feats["total_lines"] += len(lines)
        max_line = max(max_line, max((len(line) for line in lines), default=0))

        if not path.endswith(".py"):
            continue

        feats["comment_lines"] += _full_line_comments(source)
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            feats["parse_failures"] += 1
            continue

        feats["function_comment_lines"] += _in_function_comments(source, tree)
        feats["docstrings"] += _docstrings(tree)
        for node in ast.walk(tree):
            if _is_test_function(node):
                feats["test_functions"] += 1
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                feats["functions"] += 1
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                feats["imports"] += 1
            elif isinstance(node, ast.Assert):
                feats["asserts"] += 1
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "isinstance"
            ):
                feats["isinstance_calls"] += 1
            elif isinstance(node, ast.Name):
                identifiers.add(node.id)

    feats["max_line_length"] = float(max_line)
    feats["distinct_identifiers"] = float(len(identifiers))
    return feats

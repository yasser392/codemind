"""Simple AST checks for JavaScript and TypeScript. Heuristics, labelled "potential"."""

from tree_sitter import Node

from app.checks.base import Finding, Severity
from app.parsing.javascript_parser import _grammar, _parser, _text

_RULES: dict[str, tuple[Severity, str]] = {
    "js-eval": (
        "high",
        "`eval` runs a string as code. If any part comes from users, it can run their code.",
    ),
    "js-new-function": ("high", "`new Function` builds code from strings, like `eval`."),
    "js-inner-html": (
        "medium",
        "Assigning to `innerHTML` can inject HTML or scripts if the value is not escaped.",
    ),
    "js-dangerously-set-inner-html": (
        "medium",
        "`dangerouslySetInnerHTML` renders raw HTML; make sure it is sanitized.",
    ),
    "js-document-write": ("medium", "`document.write` can inject markup and blocks page loading."),
    "js-empty-catch": ("low", "An empty `catch` block hides errors."),
}


def check_javascript(path: str, source: str) -> list[Finding]:
    tree = _parser(_grammar(path)).parse(source.encode("utf-8", "replace"))
    found: list[tuple[str, int]] = []
    stack: list[Node] = [tree.root_node]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind == "call_expression":
            callee = _text(node.child_by_field_name("function"))
            if callee == "eval":
                found.append(("js-eval", node.start_point.row + 1))
            elif callee in ("document.write", "document.writeln"):
                found.append(("js-document-write", node.start_point.row + 1))
        elif (
            kind == "new_expression"
            and _text(node.child_by_field_name("constructor")) == "Function"
        ):
            found.append(("js-new-function", node.start_point.row + 1))
        elif kind in ("assignment_expression", "augmented_assignment_expression"):
            left = node.child_by_field_name("left")
            prop = (
                left.child_by_field_name("property")
                if left is not None and left.type == "member_expression"
                else None
            )
            if _text(prop) in ("innerHTML", "outerHTML"):
                found.append(("js-inner-html", node.start_point.row + 1))
        elif (
            kind == "jsx_attribute"
            and node.named_children
            and _text(node.named_children[0]) == "dangerouslySetInnerHTML"
        ):
            found.append(("js-dangerously-set-inner-html", node.start_point.row + 1))
        elif kind == "catch_clause":
            body = node.child_by_field_name("body")
            if body is not None and not [c for c in body.named_children if c.type != "comment"]:
                found.append(("js-empty-catch", node.start_point.row + 1))
        stack.extend(reversed(node.children))
    found.sort(key=lambda item: item[1])
    return [
        Finding("codemind", rule, _RULES[rule][0], "potential", _RULES[rule][1], path, line)
        for rule, line in found
    ]

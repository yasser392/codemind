"""JavaScript and TypeScript parsing with tree-sitter. The code is never executed."""

import re
from functools import cache

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from app.parsing.base import Call, Import, ParsedFile, Symbol, unique_qualname

_FUNCTION_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}
_WRAPPERS = {"memo", "forwardRef", "React.memo", "React.forwardRef", "observer"}
_CLASS_TYPES = {"class_declaration", "abstract_class_declaration", "class"}
_FUNCTION_DECLARATIONS = {"function_declaration", "generator_function_declaration"}
_SCOPES = {
    *_FUNCTION_VALUES,
    *_FUNCTION_DECLARATIONS,
    "method_definition",
}


@cache
def _parser(grammar: str) -> Parser:
    language = {
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
    }[grammar]()
    return Parser(Language(language))


def _grammar(path: str) -> str:
    lower = path.lower()
    if lower.endswith(".tsx"):
        return "tsx"
    if lower.endswith((".ts", ".mts", ".cts")):
        return "typescript"
    # JSX is common in .js files, and the TSX grammar would reject `<T>value` casts.
    return "javascript"


def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node and node.text else ""


def _line(node: Node) -> int:
    return node.start_point.row + 1


def _end_line(node: Node) -> int:
    return node.end_point.row + 1


def _string_value(node: Node | None) -> str | None:
    if node is None or node.type not in ("string", "template_string"):
        return None
    if node.type == "template_string" and any(
        c.type == "template_substitution" for c in node.children
    ):
        return None
    return _text(node)[1:-1]


def _doc_comment(node: Node) -> str | None:
    target = node.parent if node.parent and node.parent.type == "export_statement" else node
    previous = target.prev_named_sibling
    if previous is None or previous.type != "comment":
        return None
    text = _text(previous)
    if not text.startswith("/**") or previous.end_point.row + 1 < target.start_point.row:
        return None
    lines = [re.sub(r"^\s*\*\s?", "", line) for line in text[3:-2].splitlines()]
    return "\n".join(lines).strip()[:2000] or None


def _signature(node: Node) -> str:
    body = node.child_by_field_name("body")
    end = body.start_byte if body else node.end_byte
    text = node.text[: end - node.start_byte].decode("utf-8", "replace") if node.text else ""
    return re.sub(r"\s+", " ", text).strip().rstrip("{").strip()[:300]


def _callee_name(node: Node | None) -> str | None:
    if node is None:
        return None
    if node.type in ("identifier", "this", "property_identifier", "type_identifier"):
        return _text(node)
    if node.type in ("member_expression", "nested_identifier", "jsx_namespace_name"):
        obj = node.child_by_field_name("object") or node.named_children[0]
        prop = node.child_by_field_name("property") or node.named_children[-1]
        base = _callee_name(obj)
        return f"{base}.{_text(prop)}" if base else None
    if node.type == "non_null_expression" and node.named_children:
        return _callee_name(node.named_children[0])
    return None


def _pattern_names(node: Node | None) -> list[str]:
    if node is None:
        return []
    if node.type in ("identifier", "shorthand_property_identifier_pattern"):
        return [_text(node)]
    names: list[str] = []
    for child in node.named_children:
        if child.type in ("type_annotation", "property_identifier"):
            continue
        if child.type == "pair_pattern":
            names += _pattern_names(child.child_by_field_name("value"))
        elif child.type in ("assignment_pattern", "object_assignment_pattern"):
            names += _pattern_names(child.child_by_field_name("left") or child.named_children[0])
        else:
            names += _pattern_names(child)
    return names


def _function_value(node: Node | None) -> Node | None:
    """The function in `x = () => {}` or `x = memo(function X() {})`."""
    if node is None:
        return None
    if node.type in _FUNCTION_VALUES:
        return node
    callee = node.child_by_field_name("function")
    if node.type == "call_expression" and _callee_name(callee) in _WRAPPERS:
        arguments = node.child_by_field_name("arguments")
        first = arguments.named_children[0] if arguments and arguments.named_children else None
        return first if first is not None and first.type in _FUNCTION_VALUES else None
    return None


def _first_error_line(node: Node) -> int | None:
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type == "ERROR" or current.is_missing:
            return _line(current)
        if current.has_error:
            stack.extend(reversed(current.children))
    return None


class _Walker:
    def __init__(self, parsed: ParsedFile) -> None:
        self.parsed = parsed
        self.seen: dict[str, int] = {}
        self.stack: list[Symbol] = []
        self.scopes: list[set[str]] = []

    # Symbols

    def _add_symbol(
        self, node: Node, name: str, kind: str, span: Node, bases: list[str] | None = None
    ) -> Symbol:
        parent = self.stack[-1].qualname if self.stack else None
        base = f"{parent.split('#')[0]}.{name}" if parent else name
        symbol = Symbol(
            qualname=unique_qualname(self.seen, base),
            name=name,
            kind=kind,  # type: ignore[arg-type]
            start_line=_line(span),
            end_line=_end_line(span),
            signature=_signature(node),
            docstring=_doc_comment(span),
            bases=bases or [],
            parent=parent,
        )
        self.parsed.symbols.append(symbol)
        return symbol

    def _function(self, node: Node, name: str, kind: str, span: Node) -> None:
        symbol = self._add_symbol(node, name, kind, span)
        self.stack.append(symbol)
        self._scope(node)
        self.stack.pop()

    def _scope(self, function: Node) -> None:
        names: set[str] = set()
        for field in ("parameters", "parameter"):
            names.update(_pattern_names(function.child_by_field_name(field)))
        self.scopes.append(names)
        body = function.child_by_field_name("body")
        if body is not None:
            self._collect_locals(body, names)
            self.visit(body)
        self.scopes.pop()

    def _collect_locals(self, node: Node, names: set[str]) -> None:
        for child in node.named_children:
            if child.type in _SCOPES or child.type in _CLASS_TYPES:
                continue
            if child.type == "variable_declarator":
                if _function_value(child.child_by_field_name("value")) is None:
                    names.update(_pattern_names(child.child_by_field_name("name")))
            elif child.type == "catch_clause":
                names.update(_pattern_names(child.child_by_field_name("parameter")))
            self._collect_locals(child, names)

    def _class(self, node: Node, span: Node) -> None:
        name = _text(node.child_by_field_name("name")) or "default"
        bases: list[str] = []
        for heritage in (c for c in node.children if c.type == "class_heritage"):
            for clause in heritage.named_children:
                value = (
                    clause.child_by_field_name("value")
                    if clause.type == "extends_clause"
                    else clause
                )
                if clause.type != "implements_clause" and (base := _callee_name(value)):
                    bases.append(base)
        symbol = self._add_symbol(node, name, "class", span, bases)
        self.stack.append(symbol)
        for child in node.children:
            if child.type != "class_body":
                self.visit(child)
        body = node.child_by_field_name("body")
        for member in body.named_children if body else []:
            if member.type == "method_definition":
                self._function(member, _text(member.child_by_field_name("name")), "method", member)
            elif member.type in ("public_field_definition", "field_definition"):
                value = member.child_by_field_name("value")
                key = member.child_by_field_name("name") or member.child_by_field_name("property")
                if value is not None and value.type in _FUNCTION_VALUES and key is not None:
                    self._function(value, _text(key), "method", member)
                else:
                    self.visit(member)
            else:
                self.visit(member)
        self.stack.pop()

    # Imports and exports

    def _import(self, node: Node, reexport: bool = False) -> None:
        module = _string_value(node.child_by_field_name("source"))
        if module is None:
            return
        line = _line(node)
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        bound = clause.named_children if clause else []
        if not reexport and clause is None:
            self.parsed.imports.append(Import(module, line))
        for part in bound:
            if part.type == "identifier":
                self.parsed.imports.append(Import(module, line, "default", _text(part)))
            elif part.type == "namespace_import":
                alias = _text(part.named_children[-1]) if part.named_children else None
                self.parsed.imports.append(Import(module, line, "*", alias))
            elif part.type == "named_imports":
                for spec in part.named_children:
                    if spec.type == "import_specifier":
                        name = _text(spec.child_by_field_name("name"))
                        alias = _text(spec.child_by_field_name("alias")) or name
                        self.parsed.imports.append(Import(module, line, name, alias))

    def _export(self, node: Node) -> None:
        exports = self.parsed.exports
        source = _string_value(node.child_by_field_name("source"))
        declaration = node.child_by_field_name("declaration")
        value = node.child_by_field_name("value")
        is_default = any(c.type == "default" for c in node.children)
        line = _line(node)

        if source is not None:
            clause = next((c for c in node.named_children if c.type == "export_clause"), None)
            namespace = next((c for c in node.named_children if c.type == "namespace_export"), None)
            if clause is not None:
                for spec in clause.named_children:
                    name = _text(spec.child_by_field_name("name"))
                    alias = _text(spec.child_by_field_name("alias")) or name
                    self.parsed.imports.append(Import(source, line, name, alias, reexport=True))
                    exports[alias] = alias
            elif namespace is not None:
                alias = _text(namespace.named_children[-1])
                self.parsed.imports.append(Import(source, line, "*", alias, reexport=True))
                exports[alias] = alias
            else:
                self.parsed.imports.append(Import(source, line, "*", None, reexport=True))
            return

        if declaration is not None:
            before = len(self.parsed.symbols)
            self.visit(declaration)
            if declaration.type in ("lexical_declaration", "variable_declaration"):
                for declarator in declaration.named_children:
                    for name in _pattern_names(declarator.child_by_field_name("name")):
                        exports.setdefault(name, name)
            for symbol in self.parsed.symbols[before:]:
                if symbol.parent is None:
                    exports["default" if is_default else symbol.name] = symbol.name
            return

        if value is not None:
            if value.type in _CLASS_TYPES:
                self._class(value, node)
                exports["default"] = self.parsed.symbols[-1].qualname
            elif value.type in _FUNCTION_VALUES:
                name = _text(value.child_by_field_name("name")) or "default"
                self._function(value, name, "function", node)
                exports["default"] = name
            else:
                if value.type == "identifier":
                    exports["default"] = _text(value)
                self.visit(value)
            return

        for clause in (c for c in node.named_children if c.type == "export_clause"):
            for spec in clause.named_children:
                name = _text(spec.child_by_field_name("name"))
                exports[_text(spec.child_by_field_name("alias")) or name] = name

    # Walking

    def visit(self, node: Node) -> None:
        kind = node.type
        if kind == "import_statement":
            self._import(node)
            return
        if kind == "export_statement":
            self._export(node)
            return
        if kind in _CLASS_TYPES and node.child_by_field_name("name") is not None:
            self._class(node, node)
            return
        if kind in _FUNCTION_DECLARATIONS:
            self._function(node, _text(node.child_by_field_name("name")), "function", node)
            return
        if kind == "variable_declarator":
            if self._declarator(node):
                return
        elif kind in _FUNCTION_VALUES:
            self._scope(node)
            return
        elif kind == "call_expression":
            self._call_expression(node)
        elif kind == "new_expression":
            self._call(node.child_by_field_name("constructor"), node)
        elif kind in ("jsx_opening_element", "jsx_self_closing_element"):
            name_node = node.child_by_field_name("name")
            name = _callee_name(name_node)
            if name and name[:1].isupper():
                self._call(name_node, node)
        elif kind == "assignment_expression":
            self._commonjs_export(node)
        for child in node.children:
            self.visit(child)

    def _declarator(self, node: Node) -> bool:
        """Handle `const x = require(...)` and functions stored in variables."""
        value = node.child_by_field_name("value")
        name_node = node.child_by_field_name("name")
        if value is not None and value.type == "call_expression":
            callee = value.child_by_field_name("function")
            arguments = value.child_by_field_name("arguments")
            if _text(callee) == "require" and arguments and arguments.named_children:
                module = _string_value(arguments.named_children[0])
                if module is not None and name_node is not None:
                    line = _line(node)
                    if name_node.type == "identifier":
                        self.parsed.imports.append(Import(module, line, None, _text(name_node)))
                    else:
                        for name in _pattern_names(name_node):
                            self.parsed.imports.append(Import(module, line, name, name))
                    return True
        function = _function_value(value)
        in_function = bool(self.scopes)
        if function is None or in_function or name_node is None or name_node.type != "identifier":
            return False
        span = node.parent if node.parent and len(node.parent.named_children) == 1 else node
        symbol = self._add_symbol(function, _text(name_node), "function", span)
        if function is not value and value is not None:
            self._call(value.child_by_field_name("function"), value)
        self.stack.append(symbol)
        self._scope(function)
        self.stack.pop()
        return True

    def _call_expression(self, node: Node) -> None:
        callee = node.child_by_field_name("function")
        arguments = node.child_by_field_name("arguments")
        if (
            callee is not None
            and callee.type == "import"
            and arguments
            and arguments.named_children
        ):
            module = _string_value(arguments.named_children[0])
            if module is not None:
                self.parsed.imports.append(Import(module, _line(node)))
            return
        if _text(callee) == "require":
            return
        self._call(callee, node)

    def _call(self, callee: Node | None, node: Node) -> None:
        name = _callee_name(callee)
        if not name:
            return
        root = name.split(".")[0]
        local = root != "this" and any(root in scope for scope in self.scopes)
        caller = self.stack[-1].qualname if self.stack else None
        self.parsed.calls.append(Call(name, _line(node), caller, local))

    def _commonjs_export(self, node: Node) -> None:
        left = _callee_name(node.child_by_field_name("left"))
        right = node.child_by_field_name("right")
        if left == "module.exports" and right is not None:
            if right.type == "object":
                for item in right.named_children:
                    if item.type == "shorthand_property_identifier":
                        self.parsed.exports[_text(item)] = _text(item)
                    elif item.type == "pair":
                        key = _text(item.child_by_field_name("key"))
                        value = item.child_by_field_name("value")
                        if value is not None and value.type == "identifier":
                            self.parsed.exports[key] = _text(value)
            elif right.type == "identifier":
                self.parsed.exports["default"] = _text(right)
        elif (
            left
            and left.startswith(("exports.", "module.exports."))
            and right is not None
            and right.type == "identifier"
        ):
            self.parsed.exports[left.rsplit(".", 1)[1]] = _text(right)


class JavaScriptParser:
    def parse(self, path: str, source: str) -> ParsedFile:
        language = "typescript" if _grammar(path) != "javascript" else "javascript"
        parsed = ParsedFile(path, language)
        tree = _parser(_grammar(path)).parse(source.encode("utf-8", "replace"))
        root = tree.root_node
        try:
            _Walker(parsed).visit(root)
        except RecursionError:
            parsed.error = "The file is too deeply nested to analyze"
            return parsed
        if root.has_error:
            line = _first_error_line(root)
            parsed.error = f"Syntax error near line {line}" if line else "Syntax error"
        parsed.calls.sort(key=lambda call: call.line)
        return parsed

"""Python parsing with the standard library's ast module. The code is never executed."""

import ast
import warnings

from app.parsing.base import Call, Import, ParsedFile, Symbol, unique_qualname

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def _dotted(node: ast.expr) -> str | None:
    """`a.b.c` for names and attribute chains, `super().m` for super calls."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        if (
            isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "super"
        ):
            return f"super().{node.attr}"
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _base_name(node: ast.expr) -> str | None:
    return _dotted(node.value if isinstance(node, ast.Subscript) else node)


def _local_names(function: _FunctionNode) -> set[str]:
    """Parameters and assigned names of one function, without nested scopes."""
    args = function.args
    names = {a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs]}
    names.update(a.arg for a in (args.vararg, args.kwarg) if a)
    declared_outside: set[str] = set()
    stack: list[ast.AST] = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            if not isinstance(node, ast.Lambda):
                names.add(node.name)
            continue
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared_outside.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        stack.extend(ast.iter_child_nodes(node))
    return names - declared_outside


class _Visitor(ast.NodeVisitor):
    def __init__(self, parsed: ParsedFile) -> None:
        self.parsed = parsed
        self.seen: dict[str, int] = {}
        self.stack: list[Symbol] = []  # enclosing symbols
        self.locals: list[set[str]] = []  # one set per enclosing function
        self.self_names: list[str | None] = []

    # Definitions

    def _enter(self, node: ast.ClassDef | _FunctionNode, symbol: Symbol) -> None:
        self.parsed.symbols.append(symbol)
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.stack.append(symbol)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = [name for base in node.bases if (name := _base_name(base))]
        arguments = [ast.unparse(base) for base in node.bases] + [
            ast.unparse(keyword) for keyword in node.keywords
        ]
        signature = f"class {node.name}" + (f"({', '.join(arguments)})" if arguments else "")
        symbol = self._symbol(node, "class", signature, bases)
        self._enter(node, symbol)
        for child in [*node.bases, *node.keywords]:
            self.visit(child)
        for statement in node.body:
            self.visit(statement)
        self.stack.pop()

    def _visit_function(self, node: _FunctionNode) -> None:
        in_class = bool(self.stack) and self.stack[-1].kind == "class"
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        signature = f"{prefix} {node.name}({ast.unparse(node.args)})"
        if node.returns:
            signature += f" -> {ast.unparse(node.returns)}"
        symbol = self._symbol(node, "method" if in_class else "function", signature, [])
        self._enter(node, symbol)
        for default in [*node.args.defaults, *(d for d in node.args.kw_defaults if d)]:
            self.visit(default)
        positional = [*node.args.posonlyargs, *node.args.args]
        is_static = any(_dotted(d) == "staticmethod" for d in node.decorator_list)
        self_name = positional[0].arg if in_class and positional and not is_static else None
        self.self_names.append(self_name)
        self.locals.append(_local_names(node) - {self_name})
        for statement in node.body:
            self.visit(statement)
        self.locals.pop()
        self.self_names.pop()
        self.stack.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def _symbol(
        self, node: ast.ClassDef | _FunctionNode, kind: str, signature: str, bases: list[str]
    ) -> Symbol:
        parent = self.stack[-1].qualname if self.stack else None
        base = f"{parent.split('#')[0]}.{node.name}" if parent else node.name
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        docstring = ast.get_docstring(node)
        return Symbol(
            qualname=unique_qualname(self.seen, base),
            name=node.name,
            kind=kind,  # type: ignore[arg-type]
            start_line=start,
            end_line=node.end_lineno or node.lineno,
            signature=signature,
            docstring=docstring[:2000] if docstring else None,
            decorators=[name for d in node.decorator_list if (name := _dotted(_callee(d)))],
            bases=bases,
            parent=parent,
        )

    # Imports

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.parsed.imports.append(
                Import(alias.name, node.lineno, None, alias.asname or alias.name)
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.parsed.imports.append(
                Import(
                    node.module or "",
                    node.lineno,
                    alias.name,
                    alias.asname or alias.name,
                    level=node.level,
                )
            )

    # Calls

    def visit_Call(self, node: ast.Call) -> None:
        name = _dotted(node.func)
        if name:
            root = name.split(".")[0]
            self_name = self.self_names[-1] if self.self_names else None
            if self_name and root == self_name:
                name = "self" + name[len(root) :]
                root = "self"
            local = any(root in scope for scope in self.locals)
            caller = self.stack[-1].qualname if self.stack else None
            self.parsed.calls.append(Call(name, node.lineno, caller, local))
        self.generic_visit(node)


def _callee(node: ast.expr) -> ast.expr:
    return node.func if isinstance(node, ast.Call) else node


class PythonParser:
    def parse(self, path: str, source: str) -> ParsedFile:
        parsed = ParsedFile(path, "python")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # SyntaxWarning for odd escapes
                tree = ast.parse(source, filename=path)
        except SyntaxError as error:
            parsed.error = f"Syntax error on line {error.lineno}: {error.msg}"
            return parsed
        except (ValueError, MemoryError, RecursionError) as error:
            parsed.error = f"The file could not be parsed: {type(error).__name__}"
            return parsed
        _Visitor(parsed).visit(tree)
        parsed.calls.sort(key=lambda call: call.line)
        return parsed

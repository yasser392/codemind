"""Resolves imports, base classes and calls to graph nodes. Best effort, never guesses.

A binding is what a name refers to inside a file: a symbol, a file (module) or a package.
"""

import builtins
import json
import posixpath
import re
import sys
from dataclasses import dataclass
from typing import Literal

from app.parsing.base import Import, ParsedFile, Symbol

TargetKind = Literal["symbol", "file", "package"]
_PY_EXTENSIONS = (".py",)
_JS_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".d.ts", ".js", ".jsx", ".mjs", ".cjs")
_PY_BUILTINS = set(dir(builtins))
_JS_GLOBALS = set(
    [
        "Array",
        "Boolean",
        "console",
        "Date",
        "document",
        "Error",
        "JSON",
        "Map",
        "Math",
        "Number",
        "Object",
        "Promise",
        "Proxy",
        "Reflect",
        "RegExp",
        "Set",
        "String",
        "Symbol",
        "URL",
        "URLSearchParams",
        "WeakMap",
        "WeakSet",
        "window",
        "globalThis",
        "fetch",
        "setTimeout",
        "clearTimeout",
        "setInterval",
        "clearInterval",
        "parseInt",
        "parseFloat",
        "isNaN",
        "encodeURIComponent",
        "decodeURIComponent",
        "structuredClone",
        "queueMicrotask",
        "localStorage",
        "sessionStorage",
        "navigator",
        "process",
        "Buffer",
        "require",
        "super",
        "alert",
    ]
)
_MAX_DEPTH = 10


@dataclass(frozen=True)
class Target:
    kind: TargetKind
    key: str  # symbol node id ("sym:..."), file path, or package name
    via_file: str | None = None  # the file named in the import statement

    @property
    def node_id(self) -> str:
        return {"symbol": "", "file": "file:", "package": "pkg:"}[self.kind] + self.key


def symbol_id(path: str, qualname: str) -> str:
    return f"sym:{path}::{qualname}"


def _jsonc(text: str) -> dict:
    """Parse tsconfig-style JSON with comments and trailing commas."""
    text = re.sub(
        r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
        lambda m: m[0] if m[0][0] == '"' else "",
        text,
        flags=re.S,
    )
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def package_name(module: str, language: str) -> str:
    if language == "python":
        return module.split(".")[0]
    module = module.removeprefix("node:")
    parts = module.split("/")
    return "/".join(parts[:2]) if module.startswith("@") and len(parts) > 1 else parts[0]


class Resolver:
    def __init__(self, files: dict[str, ParsedFile], texts: dict[str, str]) -> None:
        self.files = files
        self.paths = set(texts)
        self.top_symbols: dict[str, dict[str, Symbol]] = {}
        self.class_members: dict[tuple[str, str], dict[str, Symbol]] = {}
        for path, parsed in files.items():
            top = self.top_symbols.setdefault(path, {})
            for symbol in parsed.symbols:
                if symbol.parent is None:
                    top.setdefault(symbol.name, symbol)
                else:
                    members = self.class_members.setdefault((path, symbol.parent), {})
                    members.setdefault(symbol.name, symbol)
            parsed.imports.sort(key=lambda i: i.line)
        self.python_roots = self._python_roots()
        self.ts_configs = self._ts_configs(texts)
        self.workspace = self._workspace_packages(texts)
        self.calls_external = 0

    # Module paths

    def _python_roots(self) -> list[str]:
        """Folders that act as import roots: parents of top-level packages, plus the repo root."""
        roots = {""}
        for path in self.paths:
            if not path.endswith("/__init__.py"):
                continue
            folder = posixpath.dirname(path)
            while (
                posixpath.dirname(folder)
                and f"{posixpath.dirname(folder)}/__init__.py" in self.paths
            ):
                folder = posixpath.dirname(folder)
            roots.add(posixpath.dirname(folder))
        return sorted(roots, key=lambda root: (-root.count("/"), root))

    def _python_module(self, module: str, roots: list[str]) -> str | None:
        relative = module.replace(".", "/")
        for root in roots:
            base = posixpath.join(root, relative) if root else relative
            for candidate in (f"{base}.py", f"{base}/__init__.py"):
                if candidate in self.paths:
                    return candidate
        return None

    def _ts_configs(self, texts: dict[str, str]) -> dict[str, tuple[str, dict[str, list[str]]]]:
        configs = {}
        for path, text in texts.items():
            if posixpath.basename(path) in ("tsconfig.json", "jsconfig.json"):
                options = _jsonc(text).get("compilerOptions", {})
                if not isinstance(options, dict):
                    continue
                folder = posixpath.dirname(path)
                base = posixpath.normpath(posixpath.join(folder, options.get("baseUrl", ".")))
                paths = options.get("paths", {})
                if isinstance(paths, dict):
                    configs[folder] = ("" if base == "." else base, paths)
        return configs

    def _workspace_packages(self, texts: dict[str, str]) -> dict[str, str]:
        packages = {}
        for path, text in texts.items():
            if posixpath.basename(path) == "package.json" and "/" in path:
                name = _jsonc(text).get("name")
                if isinstance(name, str) and name:
                    packages[name] = posixpath.dirname(path)
        return packages

    def _js_file(self, base: str) -> str | None:
        base = posixpath.normpath(base)
        if base.startswith("../") or base == "..":
            return None
        stem, extension = posixpath.splitext(base)
        candidates = [base]
        if extension in (".js", ".jsx", ".mjs", ".cjs"):  # TypeScript imports name the output file
            candidates += [stem + e for e in (".ts", ".tsx", ".mts", ".cts")]
        candidates += [base + e for e in _JS_EXTENSIONS]
        candidates += [f"{base}/index{e}" for e in _JS_EXTENSIONS]
        return next((c for c in candidates if c in self.paths and c in self.files), None)

    def _js_module(self, module: str, importer: str) -> str | None:
        if module.startswith("."):
            return self._js_file(posixpath.join(posixpath.dirname(importer), module))
        folder = posixpath.dirname(importer)
        while True:
            if folder in self.ts_configs:
                base, aliases = self.ts_configs[folder]
                for pattern, targets in aliases.items():
                    prefix, star, suffix = pattern.partition("*")
                    if not (module.startswith(prefix) and module.endswith(suffix)):
                        continue
                    if not star and module != pattern:
                        continue
                    middle = module[len(prefix) : len(module) - len(suffix)] if star else ""
                    for target in targets if isinstance(targets, list) else []:
                        found = self._js_file(posixpath.join(base, target.replace("*", middle)))
                        if found:
                            return found
                break
            if not folder:
                break
            folder = posixpath.dirname(folder)
        name = package_name(module, "javascript")
        if name in self.workspace:
            rest = module[len(name) :].lstrip("/")
            root = self.workspace[name]
            for base in ([posixpath.join(root, rest)] if rest else []) + [
                f"{root}/src/index",
                f"{root}/index",
            ]:
                if found := self._js_file(base):
                    return found
        return None

    def module_target(self, importer: str, item: Import) -> Target | None:
        language = self.files[importer].language
        if language == "python":
            if item.level:
                folder = posixpath.dirname(importer)
                for _ in range(item.level - 1):
                    folder = posixpath.dirname(folder)
                path = self._python_module(item.module, [folder]) if item.module else None
                if not item.module and f"{folder}/__init__.py" in self.paths:
                    path = f"{folder}/__init__.py" if folder else "__init__.py"
                return Target("file", path) if path else None
            own_root = next((r for r in self.python_roots if importer.startswith(r)), "")
            path = self._python_module(item.module, [own_root, *self.python_roots])
            if path:
                return Target("file", path)
            return Target("package", package_name(item.module, language))
        path = self._js_module(item.module, importer)
        if path:
            return Target("file", path)
        if item.module.startswith(("/", ".")):
            return None
        return Target("package", package_name(item.module, language))

    # Bindings

    def import_target(self, importer: str, item: Import, depth: int = 0) -> Target | None:
        """What an import statement brings into the file."""
        module = self.module_target(importer, item)
        if module is None or module.kind == "package" or item.name in (None, "*"):
            return module
        found = self.exported(module.key, item.name, depth + 1)
        if found is None and self.files[importer].language == "python":
            # `from package import submodule`
            stem = module.key.removesuffix("__init__.py").removesuffix(".py").rstrip("/")
            path = (
                self._python_module(item.name, [stem])
                if module.key.endswith("__init__.py")
                else None
            )
            if path:
                return Target("file", path)  # the submodule is the real dependency
        if found is None:
            return Target("file", module.key)
        return Target(found.kind, found.key, via_file=module.key)

    def exported(self, path: str, name: str, depth: int = 0) -> Target | None:
        """A name defined in, or re-exported by, a file."""
        if depth > _MAX_DEPTH or path not in self.files:
            return None
        parsed = self.files[path]
        local = parsed.exports.get(name, name) if parsed.language != "python" else name
        if parsed.language != "python" and name not in parsed.exports and name != "default":
            local = name
        symbol = self.top_symbols[path].get(local)
        if symbol is not None:
            return Target("symbol", symbol_id(path, symbol.qualname))
        for item in reversed(parsed.imports):
            if item.alias == local:
                found = self.import_target(path, item, depth + 1)
                # A name imported from a module that does not define it stays unresolved.
                if found is not None and found.kind == "file" and item.name not in (None, "*"):
                    return None
                return found
        for item in parsed.imports:
            if item.reexport and item.name == "*" and item.alias is None:
                module = self.module_target(path, item)
                if module and module.kind == "file":
                    found = self.exported(module.key, name, depth + 1)
                    if found:
                        return found
        return None

    def binding(self, path: str, name: str) -> Target | None:
        """What a bare name means at the top of a file."""
        symbol = self.top_symbols[path].get(name)
        if symbol is not None:
            return Target("symbol", symbol_id(path, symbol.qualname))
        for item in reversed(self.files[path].imports):
            if item.alias == name and not item.reexport:
                return self.import_target(path, item)
        return None

    # Classes

    def base_classes(self, path: str, symbol: Symbol) -> list[Target]:
        bases = []
        for base in symbol.bases:
            target = self.dotted(path, base, None)
            if (
                target is not None
                and target.kind == "symbol"
                and target.key != symbol_id(path, symbol.qualname)
            ):
                bases.append(target)
        return bases

    def method(self, class_id: str, name: str, include_self: bool = True) -> Target | None:
        """Find a method in a class or its bases, depth first, ignoring cycles."""
        seen: set[str] = set()
        stack = [class_id] if include_self else self._bases_of(class_id)
        while stack:
            current = stack.pop(0)
            if current in seen or len(seen) > 50:
                continue
            seen.add(current)
            path, qualname = current.removeprefix("sym:").split("::", 1)
            member = self.class_members.get((path, qualname), {}).get(name)
            if member is not None:
                return Target("symbol", symbol_id(path, member.qualname))
            stack.extend(self._bases_of(current))
        return None

    def _bases_of(self, class_id: str) -> list[str]:
        path, qualname = class_id.removeprefix("sym:").split("::", 1)
        symbol = next((s for s in self.files[path].symbols if s.qualname == qualname), None)
        return (
            [b.key for b in self.base_classes(path, symbol)]
            if symbol and symbol.kind == "class"
            else []
        )

    def _symbol(self, target_id: str) -> Symbol | None:
        path, qualname = target_id.split("::", 1)
        return next((s for s in self.files[path].symbols if s.qualname == qualname), None)

    # Calls

    def dotted(self, path: str, name: str, caller: Symbol | None) -> Target | None:
        parts = name.split(".")
        if parts[0] in ("self", "this", "cls") or parts[0] == "super()":
            owner = self._enclosing_class(path, caller)
            if owner is None or len(parts) != 2:
                return None
            return self.method(symbol_id(path, owner.qualname), parts[1], parts[0] != "super()")

        if len(parts) == 1 and caller is not None:
            # A function defined inside the caller or one of its parents.
            scope = caller.qualname.split("#")[0]
            while scope:
                found = self.class_members.get((path, scope), {}).get(name)
                symbol = self._find(path, scope)
                if found is not None and symbol is not None and symbol.kind != "class":
                    return Target("symbol", symbol_id(path, found.qualname))
                scope = scope.rpartition(".")[0]

        for cut in range(len(parts), 0, -1):
            head = ".".join(parts[:cut])
            target = self.binding(path, head)
            if target is None:
                continue
            rest = parts[cut:]
            return self._member(target, rest)
        return None

    def _member(self, target: Target, rest: list[str]) -> Target | None:
        for index, part in enumerate(rest):
            if target.kind == "package":
                return target
            if target.kind == "file":
                found = self.exported(target.key, part)
                if found is None:
                    return None
                target = found
            else:
                symbol = self._symbol(target.key.removeprefix("sym:"))
                if symbol is None or symbol.kind != "class":
                    return None
                found = self.method(target.key, part)
                if found is None:
                    return None
                return found if index == len(rest) - 1 else None
        return target

    def _find(self, path: str, qualname: str) -> Symbol | None:
        return next(
            (s for s in self.files[path].symbols if s.qualname.split("#")[0] == qualname), None
        )

    def _enclosing_class(self, path: str, caller: Symbol | None) -> Symbol | None:
        current = caller
        while current is not None:
            if current.kind == "class":
                return current
            current = self._find(path, current.parent) if current.parent else None
        return None

    def is_builtin(self, language: str, name: str) -> bool:
        root = name.split(".")[0]
        return root in (_PY_BUILTINS if language == "python" else _JS_GLOBALS)


STDLIB = sys.stdlib_module_names

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import ast
import importlib.util
import inspect
import sys
from collections.abc import Callable


@dataclass(slots=True)
class Tool:
    name: str
    instance: object
    func: Callable[..., object]
    path: Path | None = None


@dataclass(slots=True)
class ToolValidationResult:
    valid: bool
    tool_name: str
    path: Path | None = None
    errors: list[str] = field(default_factory=list)


class ToolValidator:
    """Validate tool files against Hydra's expected Python class shape."""

    @staticmethod
    def validate_file(path: str | Path, tool_name: str | None = None) -> ToolValidationResult:
        file_path = Path(path)
        resolved_tool_name = tool_name or file_path.stem
        result = ToolValidationResult(valid=False, tool_name=resolved_tool_name, path=file_path)

        if file_path.suffix != ".py":
            result.errors.append("Tool must be a Python file with the .py extension.")
            return result

        try:
            source = file_path.read_text(encoding="utf-8")
        except OSError as exc:
            result.errors.append(f"Could not read tool file: {exc}")
            return result

        return ToolValidator.validate_source(source, resolved_tool_name, path=file_path)

    @staticmethod
    def validate_source(source: str, tool_name: str, path: str | Path | None = None) -> ToolValidationResult:
        result = ToolValidationResult(valid=False, tool_name=tool_name, path=Path(path) if path else None)

        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            result.errors.append(f"Source is not parsable Python: {exc.msg} (line {exc.lineno})")
            return result

        tool_class = ToolValidator._find_tool_class(tree, tool_name)
        if tool_class is None:
            result.errors.append(f"Missing class '{tool_name}'.")
            return result

        run_method = ToolValidator._find_run_method(tool_class)
        if run_method is None:
            result.errors.append("Missing method 'run(self, inputs: dict)'.")
            return result

        ToolValidator._validate_run_signature(run_method, result)
        result.valid = not result.errors
        return result

    @staticmethod
    def _find_tool_class(tree: ast.AST, tool_name: str) -> ast.ClassDef | None:
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == tool_name:
                return node
        return None

    @staticmethod
    def _find_run_method(tool_class: ast.ClassDef) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        for node in tool_class.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "run":
                return node
        return None

    @staticmethod
    def _validate_run_signature(
        run_method: ast.FunctionDef | ast.AsyncFunctionDef,
        result: ToolValidationResult,
    ) -> None:
        positional_args = run_method.args.args

        if len(positional_args) != 2:
            result.errors.append("run must declare exactly two positional arguments: self and inputs.")
            return

        self_arg, inputs_arg = positional_args
        if self_arg.arg != "self":
            result.errors.append("The first run argument must be named 'self'.")

        if inputs_arg.arg != "inputs":
            result.errors.append("The second run argument must be named 'inputs'.")

        if not ToolValidator._is_dict_annotation(inputs_arg.annotation):
            result.errors.append("The 'inputs' argument must be annotated as dict.")

        if run_method.args.vararg or run_method.args.kwarg:
            result.errors.append("run must not use *args or **kwargs.")

        if run_method.args.kwonlyargs:
            result.errors.append("run must not declare keyword-only arguments.")

        if run_method.args.defaults:
            result.errors.append("run arguments must not have default values.")

    @staticmethod
    def _is_dict_annotation(annotation: ast.expr | None) -> bool:
        if annotation is None:
            return False

        if isinstance(annotation, ast.Name):
            return annotation.id == "dict"

        if isinstance(annotation, ast.Subscript) and isinstance(annotation.value, ast.Name):
            return annotation.value.id == "dict"

        return False


class ToolManager:
    """Internal registry for validated Hydra tools."""

    def __init__(self) -> None:
        self.loaded_tools: list[Tool] = []
        self._tools_by_name: dict[str, Tool] = {}

    def list_loaded(self) -> list[Tool]:
        return list(self.loaded_tools)

    def get(self, tool_name: str) -> Tool | None:
        return self._tools_by_name.get(tool_name)

    def is_loaded(self, tool_name: str) -> bool:
        return tool_name in self._tools_by_name

    def register_instance(self, tool_name: str, instance: object, path: str | Path | None = None) -> Tool:
        if self.is_loaded(tool_name):
            raise ValueError(f"Tool '{tool_name}' is already registered.")

        func = getattr(instance, "func", None)
        self._validate_runtime_tool(tool_name, func)

        loaded_tool = Tool(
            name=tool_name,
            instance=instance,
            func=func,
            path=Path(path) if path else None,
        )
        self.loaded_tools.append(loaded_tool)
        self._tools_by_name[tool_name] = loaded_tool
        return loaded_tool

    def register_file(self, path: str | Path, tool_name: str | None = None) -> Tool:
        file_path = Path(path)
        resolved_tool_name = tool_name or file_path.stem

        validation = ToolValidator.validate_file(file_path, resolved_tool_name)
        if not validation.valid:
            joined_errors = "; ".join(validation.errors)
            raise ValueError(f"Tool '{resolved_tool_name}' failed validation: {joined_errors}")

        instance = self._load_instance(file_path, resolved_tool_name)
        return self.register_instance(resolved_tool_name, instance, path=file_path)

    def unregister(self, tool_name: str) -> Tool | None:
        loaded_tool = self._tools_by_name.pop(tool_name, None)
        if loaded_tool is None:
            return None

        self.loaded_tools = [tool for tool in self.loaded_tools if tool.name != tool_name]
        return loaded_tool

    def get_tool_callables(self) -> list[Callable[..., object]]:
        return [tool.func for tool in self.loaded_tools]

    def get_by_callable_name(self, function_name: str) -> Tool | None:
        for tool in self.loaded_tools:
            if getattr(tool.func, "__name__", None) == function_name:
                return tool
        return self.get(function_name)

    def run_tool(self, function_name: str, inputs: dict | None = None) -> object:
        tool = self.get_by_callable_name(function_name)
        if tool is None:
            raise KeyError(f"Unknown tool '{function_name}'.")
        return tool.instance.run(inputs or {})

    def _load_instance(self, path: Path, tool_name: str) -> object:
        module_name = f"hydra_dynamic_tool_{tool_name}_{abs(hash(path.resolve()))}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not create import spec for tool '{tool_name}'.")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)

        tool_class = getattr(module, tool_name, None)
        if tool_class is None:
            raise ImportError(f"Tool class '{tool_name}' could not be imported.")

        return tool_class()

    def _validate_runtime_tool(self, tool_name: str, func: object) -> None:
        if func is None:
            raise ValueError(f"Tool '{tool_name}' must expose a 'func' field.")

        if not callable(func):
            raise ValueError(f"Tool '{tool_name}' has a non-callable 'func' field.")

        signature = inspect.signature(func)
        if any(
            parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            for parameter in signature.parameters.values()
        ):
            raise ValueError(f"Tool '{tool_name}' func must not use *args or **kwargs.")

        owner = func.__self__ if inspect.ismethod(func) else None
        run_method = getattr(owner, "run", None)
        if run_method is None:
            raise ValueError(f"Tool '{tool_name}' instance must define run(self, inputs: dict).")

        run_signature = inspect.signature(run_method)
        run_parameters = list(run_signature.parameters.values())
        if len(run_parameters) != 1 or run_parameters[0].name != "inputs":
            raise ValueError(
                f"Tool '{tool_name}' run method must have the signature run(self, inputs: dict)."
            )

        docstring = inspect.getdoc(func) or ""
        if not docstring.strip():
            raise ValueError(f"Tool '{tool_name}' func must have a docstring.")

        if "Args:" not in docstring:
            raise ValueError(f"Tool '{tool_name}' func docstring must contain an 'Args:' section.")

        if "Returns:" not in docstring:
            raise ValueError(f"Tool '{tool_name}' func docstring must contain a 'Returns:' section.")

        for parameter_name in signature.parameters:
            if f"{parameter_name}:" not in docstring:
                raise ValueError(
                    f"Tool '{tool_name}' func docstring must describe parameter '{parameter_name}'."
                )

from __future__ import annotations

import json
from pathlib import Path


class PyCompile:
    def __init__(self) -> None:
        self.func = self.compile_python

    def run(self, inputs: dict):
        source = str(inputs.get("source", ""))
        filename = str(inputs.get("filename", "<tool-input>"))
        return self.compile_python(source, filename)

    def compile_python(self, source: str, filename: str) -> str:
        """Compile Python source code and report syntax validity

        Args:
          source: The Python source code to compile
          filename: A virtual filename to use in compile errors

        Returns:
          A JSON string describing whether the code compiled successfully
        """
        if not source:
            return json.dumps({"ok": False, "error": "Missing required argument: source"})

        try:
            compile(source, filename, "exec")
        except SyntaxError as exc:
            return json.dumps(
                {
                    "ok": False,
                    "filename": filename,
                    "line": exc.lineno,
                    "offset": exc.offset,
                    "error": exc.msg,
                    "text": exc.text.strip() if exc.text else None,
                },
                ensure_ascii=False,
            )
        except Exception as exc:
            return json.dumps({"ok": False, "filename": filename, "error": str(exc)}, ensure_ascii=False)

        return json.dumps({"ok": True, "filename": filename}, ensure_ascii=False)

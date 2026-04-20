import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import json5
import uvicorn

# Nuitka-compatible: explicit imports so the compiler can trace all modules.
# Do NOT use importlib or dynamic imports here.
import hydra.ui  # noqa: F401

CONFIG = "config.jsonc"


def main() -> None:
    with open(CONFIG, "r", encoding="utf-8") as f:
        config = json5.load(f)

    # Pass config into the web layer before the server starts.
    hydra.ui.set_config(config)

    # Resolve the directory that contains index.html.
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # When compiled with Nuitka the __file__ of sub-modules may point inside a
    # .dist folder, so we resolve the static path relative to main.py instead.
    hydra.ui.set_base_dir(base_dir)

    uvicorn.run(
        # Pass the app object directly – avoids the "module:app" string lookup
        # that breaks under Nuitka because the module is embedded, not a file.
        app=hydra.ui.app,
        host="127.0.0.1",
        port=8000,
        # Reload must be off for compiled binaries.
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
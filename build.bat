@echo off

python -m nuitka ^
  --standalone ^
  --windows-console-mode=force ^
  --output-dir=dist ^
  --output-filename=HydraAI.exe ^
  --company-name="HydraAI" ^
  --product-name="HydraAI" ^
  --file-version=1.0.0.0 ^
  --product-version=1.0.0.0 ^
  --include-data-files=config.jsonc=config.jsonc ^
  --include-data-files=hydra/hydraUI.css=hydra/hydraUI.css ^
  main.py
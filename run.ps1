$ErrorActionPreference = "Stop"
uv sync --frozen --link-mode=copy
uv run pytest -q
uv run python -m voiceguard.demo

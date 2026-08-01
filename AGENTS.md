# Gmail MCP repository guidance

- Bootstrap the repository-local environment with `uv sync --frozen --group dev`.
- Verify the lock with `uv lock --check`.
- Run tests with `uv run --frozen pytest`.
- Run lint with `uv run --frozen flake8 src tests`.
- Build release artifacts with `uv build` (the build-system requirements are exact pins).
- Inspect release contents with `tar -tf dist/gmail_mcp-*.tar.gz` and `unzip -l dist/gmail_mcp-*.whl` before publishing.
- Add dependencies through `uv add`; never install project packages directly with `pip`.
- Keep real Gmail and OAuth credentials only in `~/.config/dev-secrets/gmail_mcp.env` on the VM.
- Start the service with `./scripts/dev-compose up --build`; do not load the secret file into an interactive shell.
- Do not read or modify sibling repositories or files outside this repository unless the user explicitly requests it.
- Do not commit secrets, `.env` files, virtual environments, caches, generated data, or Codex state.

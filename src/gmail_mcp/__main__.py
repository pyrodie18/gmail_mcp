"""Command-line entrypoint for the Gmail MCP server."""

from gmail_mcp.app import create_app
from gmail_mcp.config import load_config


def main() -> None:
    """
    Start the ASGI server with uvicorn.

    Returns:
        None: This function blocks until the server exits.
    """
    import uvicorn

    config = load_config()
    uvicorn.run(create_app(config), host=config.host, port=config.port, log_level=config.log_level.lower())


if __name__ == "__main__":
    main()

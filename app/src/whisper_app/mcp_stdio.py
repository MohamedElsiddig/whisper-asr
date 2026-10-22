"""stdio MCP server for Claude Desktop, run inside the app container:

  docker exec -i whisper-asr-app-1 python -m whisper_app.mcp_stdio

Same tools as /mcp. Every call is forwarded to the app's HTTP MCP endpoint (APP_INTERNAL_URL, default
http://127.0.0.1:9000), so the app process remains the single queue/DB owner. stdout carries the MCP
protocol only; all logs go to stderr.
"""
import logging
import sys

from .config import Settings
from .mcp_tools import ProxyBackend, build_mcp


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    url = Settings().app_internal_url.rstrip("/") + "/mcp"
    build_mcp(ProxyBackend(url)).run("stdio")


if __name__ == "__main__":
    main()

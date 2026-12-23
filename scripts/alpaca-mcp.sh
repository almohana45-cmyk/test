#!/usr/bin/env bash
# Starts Alpaca's official MCP server with market-data tools only. Keys come from .env, never from a committed file.
# Paper mode and the read-only toolsets are set last, so .env cannot widen them.
set -euo pipefail
cd "$(dirname "$0")/.."
key() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -1; }
export ALPACA_API_KEY="${ALPACA_API_KEY:-$(key ALPACA_API_KEY)}" ALPACA_SECRET_KEY="${ALPACA_SECRET_KEY:-$(key ALPACA_SECRET_KEY)}"
export ALPACA_PAPER_TRADE=true ALPACA_TOOLSETS=stock-data,news,assets,corporate-actions
exec uvx alpaca-mcp-server==2.4.1

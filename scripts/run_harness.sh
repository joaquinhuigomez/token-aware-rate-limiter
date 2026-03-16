#!/bin/bash
# One-command test harness runner
set -e

CONFIG="${1:-configs/openclaw_4agents.yaml}"
SCENARIO="${2:-all}"

echo "=== Token Rate Limiter Test Harness ==="

# Check if Redis is running, start if needed
if ! redis-cli ping > /dev/null 2>&1; then
    echo "Starting Redis..."
    redis-server --daemonize yes
    sleep 1
    if ! redis-cli ping > /dev/null 2>&1; then
        echo "ERROR: Failed to start Redis"
        exit 1
    fi
    echo "Redis started."
else
    echo "Redis already running."
fi

# Check if the server is already running
if curl -s http://localhost:8000/health > /dev/null 2>&1; then
    echo "Server already running at localhost:8000"
else
    echo "Starting FastAPI server..."
    TRL_CONFIG="$CONFIG" uvicorn server.app:app --host 0.0.0.0 --port 8000 &
    SERVER_PID=$!
    trap "kill $SERVER_PID 2>/dev/null" EXIT
    sleep 2
fi

echo "Running test harness..."
python3 -m harness.runner --config "$CONFIG" --scenario "$SCENARIO"

echo ""
echo "Done! Check docs/benchmarks.md for results."
echo "Charts saved to docs/charts/"

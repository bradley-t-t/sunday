#!/bin/sh
# Ask the brain a spoken question from this Mac and hear the answer.
exec "$(dirname "$0")/../.venv/bin/python" "$(dirname "$0")/services/cubes/FakeCubeService.py" "$@"

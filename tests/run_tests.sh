#!/bin/bash
set -e
echo "=== Running QA Sandbox Automated Test Suite ==="
python3 tests/test_sandbox.py
echo "=== All Tests Completed Successfully ==="

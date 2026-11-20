#!/bin/bash
set -e
echo "======================================================="
echo "   RUNNING QA SANDBOX AUTOMATED TEST SUITE             "
echo "======================================================="

python3 tests/audit_offline.py
python3 tests/test_sandbox.py
python3 tests/test_headless_chrome.py

echo "======================================================="
echo "   ALL TEST SUITES PASSED WITHOUT ERRORS!             "
echo "======================================================="

#!/bin/bash
set -euo pipefail

# Ensure script operates from repository root regardless of current working directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

echo "======================================================="
echo "   QA SANDBOX AUTOMATED TEST SUITE & CI RUNNER         "
echo "======================================================="
echo "Project Directory: $PROJECT_ROOT"
echo "Target HTML:       $PROJECT_ROOT/index.html"
echo "Timestamp:         $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
echo "-------------------------------------------------------"

echo -e "\n[1/4] Running Offline Zero-Dependency Audit..."
python3 tests/audit_offline.py

echo -e "\n[2/4] Running 13 Comprehensive DOM & Architecture Tests..."
python3 tests/test_sandbox.py

echo -e "\n[3/6] Running Headless Chrome Live JS & CDP Runtime Verification..."
python3 tests/test_headless_chrome.py

echo -e "\n[4/6] Running Documentation Contract Gate..."
python3 tests/test_docs_contract.py

echo -e "\n[5/6] Running Accessibility Regression Suite..."
python3 tests/test_accessibility.py

echo -e "\n[6/6] Running Performance & DOM Growth Suite..."
python3 tests/test_performance.py

echo -e "\n[Mirror] Verifying Root Mirror Deliverable Parity..."
if [ -f "/home/user/index.html" ]; then
    diff -u "$PROJECT_ROOT/index.html" "/home/user/index.html"
    echo "✓ Root mirror (/home/user/index.html) is bit-for-bit identical to deliverable"
else
    echo "⚠ Warning: /home/user/index.html mirror file does not exist"
fi

echo "======================================================="
echo "   ALL TEST SUITES PASSED WITHOUT ERRORS (100% GREEN)  "
echo "======================================================="

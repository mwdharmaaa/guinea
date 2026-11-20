#!/usr/bin/env python3
import os
import sys
import re

print("Running Sandbox Automated Verifier...")
HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
assert os.path.exists(HTML_PATH), "index.html not found!"
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 1: Basic Document Structure
assert "<!DOCTYPE html>" in HTML_CONTENT, "Missing standard DOCTYPE"
assert '<meta charset="UTF-8">' in HTML_CONTENT, "Missing UTF-8 charset"
assert '<html lang="id"' in HTML_CONTENT or '<html lang="en"' in HTML_CONTENT, "Missing html lang tag"
print("✓ Test 1 Passed: Document structure conforms to standard HTML5")

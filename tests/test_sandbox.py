#!/usr/bin/env python3
import os
import sys
import re

print("Running Sandbox Automated Verifier...")
HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
assert os.path.exists(HTML_PATH), "index.html not found!"
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()
print("✓ index.html successfully loaded")

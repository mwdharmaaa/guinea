#!/usr/bin/env python3
import os
import re

print("Running Offline Zero-Dependency Audit...")
index_path = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(index_path, "r", encoding="utf-8") as f:
    html = f.read()

urls = re.findall(r'https?://[^\s"\'<>]+', html)
external_cdns = [u for u in urls if not u.startswith("http://www.w3.org")]
if external_cdns:
    print(f"FAILED: Found external network URLs: {external_cdns}")
    exit(1)
print(f"PASSED: 0 external URLs found. File is 100% self-contained ({len(html)} bytes).")

# Selector Resilience Guide

| Selector Type | Example | Fragility | Recommendation |
|---|---|---|---|
| Auto-generated Class | `.btn-dyn-a8b2` | High | Do NOT use |
| Positional Index | `div:nth-child(3)` | High | Breaks on DOM mutation |
| Invariant Data QA | `[data-qa="..."]` | Invariant | Recommended |
| Semantic Role | `[role="button"]` | Invariant | Recommended |

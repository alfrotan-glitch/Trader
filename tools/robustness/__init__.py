"""TRADER Quantitative Strategy Reliability & Robustness Program.

Offline research tooling (Phases 1-6 analysis) plus the one-click runner
entry point (Phase 7). Pure Python, no third-party dependencies:

- ``metrics``    - performance and risk metrics (equity series, trade lists)
- ``forensics``  - trade/position forensics (Phase 3)
- ``robustness`` - OOS, walk-forward, Monte Carlo, stress tests (Phase 5)
- ``registry``   - research-trial registry (Phase 1)
- ``evidence``   - loading repository evidence (equity CSVs, reports, plans)
- ``runner``     - the one-click robustness-research orchestrator (Phase 7)
"""
from . import evidence, forensics, metrics, registry, robustness  # noqa: F401

__all__ = ['metrics', 'forensics', 'robustness', 'registry', 'evidence']

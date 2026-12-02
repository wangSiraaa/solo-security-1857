"""Self-contained test runner (stdlib only; pytest is not available offline).

Run:  python3 -m tests.run_tests
Runs both the original probe-station suite (``test_suite``) and the ruler
leave-one-out / dispatch suite (``test_ruler_suite``).  Each ``test_*``
function is executed and a summary printed.  Exit code 1 on any failure.
"""

from __future__ import annotations

import sys
import traceback


MODULES = ("tests.test_suite", "tests.test_ruler_suite")


def _run_module(module_name: str):
    module = __import__(module_name, fromlist=["*"])
    tests = [
        (name, fn)
        for name, fn in sorted(vars(module).items())
        if name.startswith("test_") and callable(fn)
    ]
    failures = []
    for name, fn in tests:
        try:
            fn()
            print(f"PASS [{module_name.split('.')[-1]}] {name}")
        except Exception:  # noqa: BLE001
            failures.append(name)
            print(f"FAIL [{module_name.split('.')[-1]}] {name}")
            traceback.print_exc()
    return len(tests), failures


def main() -> int:
    total = 0
    all_failures = []
    for module_name in MODULES:
        print(f"\n===== {module_name} =====")
        n, failures = _run_module(module_name)
        total += n
        all_failures.extend((module_name, f) for f in failures)
    print(f"\n{total - len(all_failures)}/{total} checks passed")
    if all_failures:
        print("Failed:")
        for module_name, name in all_failures:
            print(f"  {module_name}::{name}")
    return 1 if all_failures else 0


if __name__ == "__main__":
    sys.exit(main())

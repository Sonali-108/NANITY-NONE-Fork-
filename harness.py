"""Entry-point alias required by the competition layout (serve.py / harness.py).

The harness lives in serve.py and ple_harness/; this module re-exports it so either name works.
"""
from serve import make_client, solve  # noqa: F401

if __name__ == "__main__":
    import taskbridge

    taskbridge.run(solve)

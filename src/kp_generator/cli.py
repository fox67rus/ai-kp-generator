"""Command-line entry point."""

import argparse
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the kp-generator CLI."""
    return argparse.ArgumentParser(
        prog="kp-generator",
        description="Generate personalized commercial proposals (PDF) from a client list.",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    build_parser().parse_args(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

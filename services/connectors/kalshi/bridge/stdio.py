"""Run the shared Kalshi tools over local stdio without account credentials."""

from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bridge.oauth_server import make_mcp, reject_shared_credentials


def main():
    if len(sys.argv) != 1:
        raise SystemExit("The Kalshi stdio bridge takes no arguments.")
    try:
        reject_shared_credentials()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    # An approved, listener-free delegated sign-in for this child is pending.
    # Never inherit an upstream token or the HTTP bridge request context.
    make_mcp(None, token_provider=lambda: None).run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()

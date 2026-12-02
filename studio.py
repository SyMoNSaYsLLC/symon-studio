"""Windows entry point for the verified local Studio."""
import argparse
import sys


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["download-runtime", "download-model", "launch", "launch-images", "prepare-host", "status",
                                       "server", "gaming", "restore-display", "_guard"])
    cli.add_argument("session", nargs="?", help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.action == "_guard":
        if not args.session:
            cli.error("_guard requires a session ID")
    elif args.session is not None:
        cli.error(f"{args.action} does not accept a positional argument")
    if sys.platform != "win32":
        cli.exit(2, "This CUDA profile requires Windows x64.\n")
    from runtime import download
    if args.action == "download-model":
        download.model()
    elif args.action == "download-runtime":
        download.runtime()
    elif args.action == "launch-images":
        from runtime.config import STUDIO_URL
        from studio_app.api import create_app
        from studio_app.images import ImageRuntime
        from studio_app.server import serve

        print(f"Open {STUDIO_URL}/#images · Ctrl+C to stop image mode", flush=True)
        serve(create_app(None, None, images=ImageRuntime()))
    elif args.action == "launch":
        from runtime.config import BIN, STUDIO_URL

        binary = BIN / "llama-server.exe"
        if not binary.is_file():
            cli.exit(1, f"Pinned Windows CUDA runtime is missing at {binary}. "
                     "Run studio.py download-runtime before launching.\n")
        from runtime.launch import serving_model
        from studio_app.api import create_app
        from studio_app.server import serve
        with serving_model() as (process, evidence):
            print(f"Open {STUDIO_URL} · Ctrl+C to stop both servers", flush=True)
            serve(create_app(process, evidence))
    else:
        from runtime import host
        from runtime import display
        if args.action == "_guard":
            host.guard(args.session)
        elif args.action == "status":
            host.report()
        else:
            with host.lock():
                if args.action == "restore-display":
                    previous = host.state()
                    if previous and display.SAVE.exists():
                        display.atomic_json(host.MODE, previous | {"phase": "display-restored"})
                    display.restore()
                    print("Display recovery complete.")
                else:
                    {"server":host.server, "gaming":host.gaming, "prepare-host":host.prepare}[args.action]()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(str(exc))

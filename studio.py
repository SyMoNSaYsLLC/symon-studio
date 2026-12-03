"""Windows entry point for the verified local Studio."""
import argparse
import sys
from runtime.config import CONTEXT_20B


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["download-runtime", "download-model", "launch", "launch-images", "prepare-host", "status",
                                       "server", "gaming", "server-display", "restore-display", "_guard", "_display-guard"])
    cli.add_argument("session", nargs="?", help=argparse.SUPPRESS)
    cli.add_argument("--profile", help="Reviewed profile ID for launch (defaults to symon-1.0-20b).")
    cli.add_argument("--context", type=int, choices=CONTEXT_20B,
                     help="Native 20B context in tokens. Larger contexts reserve more GPU KV memory.")
    args = cli.parse_args()
    if args.profile is not None and args.action not in {"launch", "launch-images"}:
        cli.error("--profile is only valid with launch or launch-images")
    if args.context is not None and args.action != "launch":
        cli.error("--context requires native 20B launch")
    if args.action in {"_guard", "_display-guard"}:
        if not args.session:
            cli.error("A display guard requires a session ID")
    elif args.session is not None:
        cli.error(f"{args.action} does not accept a positional argument")
    if sys.platform != "win32":
        cli.exit(2, "This CUDA profile requires Windows x64.\n")
    from runtime import download
    if args.action == "download-model":
        download.model()
    elif args.action == "download-runtime":
        download.runtime()
    elif args.action in {"launch", "launch-images"}:
        from runtime.config import ALIAS, BIN, STUDIO_URL
        from runtime.profiles import IMAGE_ID, get_profile, resolve_artifacts
        from studio_app.api import create_app
        from studio_app.server import serve

        default_id = IMAGE_ID if args.action == "launch-images" else ALIAS
        profile = get_profile(default_id if args.profile is None else args.profile)
        if args.context is not None:
            if profile.id != ALIAS:
                cli.error("--context is supported only for the default 20B profile")
            from dataclasses import replace
            profile = replace(profile, context=args.context)
        if args.action == "launch-images" and profile.id != IMAGE_ID:
            cli.error("launch-images requires the Studio image profile")
        if profile.reason:
            cli.exit(1, profile.reason + "\n")
        if profile.runtime == "stable-diffusion.cpp":
            from runtime.launch import check_ports, native_profile_lock
            from studio_app.images import ImageRuntime

            with native_profile_lock():
                check_ports()
                checkpoint, = resolve_artifacts(profile)
                images = ImageRuntime(checkpoint=checkpoint)
                if reason := images.missing():
                    cli.exit(1, reason + "\n")
                print(f"Open {STUDIO_URL}/#images · {profile.label} · Ctrl+C to stop", flush=True)
                serve(create_app(None, None, images=images, profile=profile))
        elif profile.runtime == "llama.cpp":
            if profile.accepts_image:
                from studio_app.images import missing_decoder
                if reason := missing_decoder():
                    cli.exit(1, reason + "\n")
            if not (BIN / "llama-server.exe").is_file():
                cli.exit(1, "Pinned Windows CUDA runtime is missing. Run studio.py download-runtime.\n")
            from runtime.launch import serving_model

            with serving_model(profile) as (process, evidence):
                print(f"Open {STUDIO_URL} · {profile.id} · Ctrl+C to stop both servers", flush=True)
                serve(create_app(process, evidence, profile=profile))
        else:
            cli.exit(1, "This profile does not have a registered Windows adapter.\n")
    else:
        from runtime import host
        from runtime import display_session
        if args.action == "_guard":
            host.guard(args.session)
        elif args.action == "_display-guard":
            display_session.guard(args.session)
        elif args.action == "status":
            host.report()
        else:
            with host.lock():
                if args.action == "restore-display":
                    display_session.restore()
                    print("Display recovery complete.")
                elif args.action == "server-display":
                    display_session.start()
                else:
                    {"server":host.server, "gaming":host.gaming, "prepare-host":host.prepare}[args.action]()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(str(exc))

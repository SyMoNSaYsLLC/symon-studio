"""Stage Debian Trixie's compiler and Python 3.13 headers in the non-root vLLM lab."""
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tempfile


def check(compiler):
    with tempfile.TemporaryDirectory() as td:
        source = Path(td) / "version.c"
        library = Path(td) / "version.so"
        source.write_text("#include <Python.h>\nint version(void){return PY_VERSION_HEX >> 16;}\n")
        subprocess.run([str(compiler), "-shared", "-fPIC", str(source), "-o", str(library)], check=True)
        if ctypes.CDLL(str(library)).version() != 0x030D:
            raise RuntimeError("The staged toolchain must compile against Python 3.13 headers.")


def main():
    if (os.geteuid() == 0 or platform.machine() != "x86_64"
            or platform.freedesktop_os_release().get("VERSION_CODENAME") != "trixie"):
        raise ValueError("Use an ordinary user on Debian Trixie amd64.")
    lab = Path.home() / ".local/share/SymonStudio/vllm-0.34.0"
    lab.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (lab / "compiler-setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        wrappers = lab / "toolchain-bin"
        if wrappers.exists():
            check(wrappers / "cc")
            print(f"Verified the existing compiler at {wrappers}")
            return
        private = Path(tempfile.mkdtemp(dir=lab, prefix="debian-toolchain-"))
        try:
            stage(private)
            wrappers.symlink_to(private / "toolchain-bin", target_is_directory=True)
        except BaseException:
            shutil.rmtree(private)
            raise


def stage(lab):
    tree, wrappers = lab / "compiler", lab / "toolchain-bin"
    receipt = lab / "compiler-packages.json"
    tree.mkdir(mode=0o700, exist_ok=False)
    wrappers.mkdir(mode=0o700, exist_ok=False)
    plan = subprocess.check_output(["apt-get", "-s", "--no-install-recommends", "--no-remove",
                                    "install", "gcc", "g++", "python3.13-dev"], text=True,
                                   env=dict(os.environ, LC_ALL="C"))
    packages = re.findall(r"(?m)^Inst (\S+) (?:\[[^]]+\] )?\((\S+)", plan)
    hashes = {}
    with tempfile.TemporaryDirectory(dir=lab) as td:
        if packages:
            subprocess.run(["apt-get", "download", *(f"{name}={version}" for name, version in packages)],
                           cwd=td, check=True)
        for package in sorted(Path(td).glob("*.deb")):
            with package.open("rb") as source:
                hashes[package.name] = hashlib.file_digest(source, "sha256").hexdigest()
            subprocess.run(["dpkg-deb", "-x", str(package), str(tree)], check=True)

    linker = tree / "usr/lib/x86_64-linux-gnu/libc.so"
    if linker.exists():
        static = "/usr/lib/x86_64-linux-gnu/libc_nonshared.a"
        script = linker.read_text()
        if script.count(static) != 1 or not (tree / static[1:]).is_file():
            raise ValueError("Unrecognized Debian libc development linker script.")
        linker.write_text(script.replace(static, '"' + str(tree / static[1:]) + '"'))
    for name, binary in (("cc", "gcc"), ("gcc", "gcc"), ("c++", "g++"), ("g++", "g++")):
        compiler = tree / "usr/bin" / binary
        if not compiler.exists():
            compiler = Path("/usr/bin") / binary
        script = [
            "#!/bin/sh", "set -eu", f"tree={shlex.quote(str(tree))}", 'export PATH="$tree/usr/bin:/usr/bin:/bin"',
            'export LD_LIBRARY_PATH="$tree/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"',
            'export LIBRARY_PATH="$tree/usr/lib/x86_64-linux-gnu${LIBRARY_PATH:+:$LIBRARY_PATH}"',
            'export CPATH="$tree/usr/include/python3.13:$tree/usr/include/x86_64-linux-gnu/python3.13:'
            '/usr/include/python3.13:/usr/include/x86_64-linux-gnu/python3.13:$tree/usr/include:'
            '$tree/usr/include/x86_64-linux-gnu${CPATH:+:$CPATH}"',
            f'exec {shlex.quote(str(compiler))} -B"$tree/usr/libexec/gcc/x86_64-linux-gnu/14/" '
            '-B/usr/libexec/gcc/x86_64-linux-gnu/14/ -B"$tree/usr/lib/gcc/x86_64-linux-gnu/14/" "$@"',
        ]
        wrapper = wrappers / name
        wrapper.write_text("\n".join(script) + "\n")
        wrapper.chmod(0o700)
    check(wrappers / "cc")
    receipt.write_text(json.dumps(hashes, indent=2) + "\n")
    print(f"Debian compiler and Python.h check passed. Package digests: {receipt}")


if __name__ == "__main__":
    main()

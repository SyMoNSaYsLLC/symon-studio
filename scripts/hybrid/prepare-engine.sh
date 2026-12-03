#!/bin/sh
# Stage a verified first-party Linux runtime in a fresh user directory.
set -eu
if [ "$#" -ne 1 ]; then
    echo "Usage: sh scripts/hybrid/prepare-engine.sh /absolute/new/directory" >&2
    exit 2
fi
case "$1" in /*) ;; *) echo "Use an absolute destination." >&2; exit 2 ;; esac
if [ "$(uname -s)" != Linux ] || [ "$(uname -m)" != x86_64 ]; then
    echo "The release requires x86_64 Linux." >&2
    exit 1
fi
for tool in curl sha256sum tar dpkg-deb ldd; do
    command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
dest=$1
umask 077
mkdir -p "$(dirname "$dest")"
mkdir "$dest"
mkdir "$dest/downloads" "$dest/cuda"
cd "$dest/downloads"
fetch() {
    file=$1
    curl --fail --location --proto '=https' --proto-redir '=https' --retry 2 -o "$file.part" "$2"
    printf '%s  %s.part\n' "$3" "$file" | sha256sum --check --status || { echo "Hash mismatch for $file" >&2; exit 1; }
    mv "$file.part" "$file"
}
release=https://github.com/SyMoNSaYsLLC/SyMoNeuRaL-Runtime-Artifacts/releases/download/llm-engine-619b918f
nvidia=https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64
fetch engine.tar.gz "$release/symoneural-llm-engine-619b918f.tar.gz" 54a124a7c6b968b1f9f0938edcc6f218fdd83da9f646dba0b333e5b09d3a7afa
fetch cudart.deb "$nvidia/cuda-cudart-13-0_13.0.96-1_amd64.deb" 26379af809e305aa73f3349b5b86101454bd589da0a04d36a5a101e254a29c28
fetch cublas.deb "$nvidia/libcublas-13-0_13.1.0.3-1_amd64.deb" 3e2eb755a42e2cd8b311cfc6a967017b36a1425cbfb483dc4a4e73fb031459cd
tar --no-same-owner -xzf engine.tar.gz -C "$dest"
dpkg-deb -x cudart.deb "$dest/cuda"
dpkg-deb -x cublas.deb "$dest/cuda"
cd "$dest"
printf '%s  %s\n' 619b918f3f0ac3629c1270320460893627fb8c78d0d4cb22f08e827380d0f35a bin/symoneural-llm | sha256sum -c -
LD_LIBRARY_PATH="$dest/bin:$dest/cuda/usr/local/cuda-13.0/targets/x86_64-linux/lib:/usr/lib/wsl/lib"
export LD_LIBRARY_PATH
unset LD_PRELOAD LD_AUDIT
ldd -v bin/symoneural-llm > library-resolution.txt
ldd -v bin/libsymoneural_tensor_cuda.so.0 >> library-resolution.txt
if grep -F 'not found' library-resolution.txt; then
    echo "The Linux userspace or WSL driver cannot resolve the required libraries. See library-resolution.txt." >&2
    exit 1
fi
echo "Staged release and CUDA user libraries in $dest. Actual inference is checked by runtime.hybrid_engine."

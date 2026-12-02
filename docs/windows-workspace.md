# Symon Studio Windows workspace

Start here when running, rebuilding, or troubleshooting this machine. This is the workspace root. The Git checkout is now [at the workspace root](../README.md).

| Location | Use it for |
| --- | --- |
| src (workstation-only: `../src/README.md`; not included in a clone) | Independent upstream runtime source used for qualification. |
| models (workstation-only: `../models/README.md`; not included in a clone) | Original and branded GGUFs, hashes and provenance. |
| build (workstation-only: `../build/README.md`; not included in a clone) | Native llama.cpp build output and the compiler layout. |
| envs (workstation-only: `../envs/README.md`; not included in a clone) | Installed CUDA toolkits and recovery from package locks. |
| [tools](../tools/README.md) | CUDA verification utilities, Miniforge, and MCP Inspector. |
| reports (workstation-only: `../reports/README.md`; not included in a clone) | Test evidence, comparison results, and runbooks. |
| toolchains/cuda/pkgs/13.5/ | Local Conda archives and extracted packages for CUDA 13.5. |
| toolchains/cuda/pkgs/13.0.3/ | Local Conda archives and extracted packages for CUDA 13.0.3. |

To run Studio, follow the [branded Windows launch guide](../deploy/LOCAL-BRANDED-STUDIO.md). To qualify a new toolchain, start at build (workstation-only: `../build/README.md`; not included in a clone). To find the raw output for an existing claim, start at reports (workstation-only: `../reports/README.md`; not included in a clone).

The CUDA .mht files beside this guide are private reading copies excluded from Git. Cuda.original-20261202T063521Z.mht is the preserved original. They are not installer inputs or test evidence. Keep generated binaries, toolchains, model weights, credentials and machine logs outside the Git checkout.

Set CONDA_PKGS_DIRS to the absolute path for the matching toolkit in the shell that runs Conda. Do not set it globally. The installed prefixes remain in envs/. Older receipts and Conda metadata may show the original cache paths as provenance; they are not instructions to recreate those folders.

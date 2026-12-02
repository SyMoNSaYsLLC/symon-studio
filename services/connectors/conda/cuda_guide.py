"""Curated offline index of public NVIDIA CUDA Programming Guide topics."""

import json
import re

ROOT = "https://docs.nvidia.com/cuda/cuda-programming-guide/"
PATHS = {"features": "04-special-topics/", "appendices": "05-appendices/"}
ROWS = json.loads("[[\"unified-memory\",\"Unified Memory\",\"managed memory residency migration page faults\",\"Understand managed allocations and where pages reside; check Windows-specific behavior before assuming Linux parity.\",\"features\",\"4.1\"],[\"cuda-graphs\",\"CUDA Graphs\",\"capture replay launch overhead inference\",\"Reuse a repeated launch sequence to reduce dispatch overhead; profile before and after.\",\"features\",\"4.2\"],[\"stream-ordered-memory-allocation\",\"Stream-ordered memory allocator\",\"cudaMallocAsync cudaFreeAsync pool allocations\",\"Use stream-ordered allocation and release with a memory pool; check device support first.\",\"features\",\"4.3\"],[\"cooperative-groups\",\"Cooperative Groups\",\"thread groups tiles grid sync\",\"Express which groups of threads coordinate; check cooperative launch requirements for grid-wide work.\",\"features\",\"4.4\"],[\"programmatic-dependent-launch\",\"Programmatic dependent launch\",\"overlap dependency same stream launch\",\"Read the launch and synchronization contract before trying to overlap dependent kernels.\",\"features\",\"4.5\"],[\"fine-grained-synchronization\",\"Fine-grained synchronization\",\"atomics flags wait signal ordering\",\"Choose synchronization that matches the participants and memory scope.\",\"features\",\"4.6\"],[\"green-contexts\",\"Green contexts\",\"streaming multiprocessor partition isolation\",\"Review resource partitioning and query driver/device support instead of assuming availability.\",\"features\",\"4.7\"],[\"locality-domains\",\"Locality domains\",\"topology device placement\",\"Review how to group work and memory by locality before selecting a placement strategy.\",\"features\",\"4.8\"],[\"lazy-loading\",\"Lazy loading\",\"startup module kernels CUDA_MODULE_LOADING\",\"Diagnose startup and first-launch differences; record the environment variable and runtime version.\",\"features\",\"4.9\"],[\"error-log-management\",\"Error log management\",\"diagnostics troubleshooting logs\",\"Look up how CUDA exposes error records; distinguish this from application logging.\",\"features\",\"4.10\"],[\"async-barriers\",\"Asynchronous barriers\",\"arrive wait sync shared memory\",\"Coordinate arrivals and waits inside appropriate kernel scopes.\",\"features\",\"4.11\"],[\"pipelines\",\"Pipelines\",\"prefetch cp.async double buffering cuda pipeline\",\"Stage asynchronous copies and compute in a repeated kernel pipeline.\",\"features\",\"4.12\"],[\"async-copies\",\"Asynchronous data copies\",\"memcpy_async TMA tensor memory accelerator\",\"Check the copy mechanism and its target requirements; the CC 10.7 TMA data-validity reporting footnote does not apply to CC 12.0.\",\"features\",\"4.13\"],[\"cluster-launch-control\",\"Cluster launch control\",\"work stealing thread block cluster Blackwell\",\"Consult the feature-specific target and launch requirements before using work stealing.\",\"features\",\"4.14\"],[\"l2-cache-control\",\"L2 cache control\",\"persisting cache residency access policy window\",\"Tune reuse only after checking support and measuring cache behavior.\",\"features\",\"4.15\"],[\"memory-sync-domains\",\"Memory synchronization domains\",\"fence traffic isolation ordering\",\"Review how domains interact with fences and cross-domain communication.\",\"features\",\"4.16\"],[\"inter-process-communication\",\"Interprocess communication\",\"IPC share memory event handle\",\"Check OS, driver mode, and API restrictions before sharing resources across processes.\",\"features\",\"4.17\"],[\"virtual-memory-management\",\"Virtual memory management\",\"cuMemMap address reserve map access\",\"Separate address reservation, physical allocation, and mapping when you need explicit control.\",\"features\",\"4.18\"],[\"compute-fabric-transport\",\"Compute fabric transport\",\"fabric handles multi gpu multi node\",\"Review platform and infrastructure prerequisites; not assumed for this workstation.\",\"features\",\"4.19\"],[\"extended-gpu-memory\",\"Extended GPU Memory\",\"EGM fabric memory\",\"Review hardware and platform prerequisites; not assumed for this workstation.\",\"features\",\"4.20\"],[\"dynamic-parallelism\",\"CUDA Dynamic Parallelism\",\"device side launch child kernel\",\"Review device-side kernel launches and their toolchain/runtime requirements.\",\"features\",\"4.21\"],[\"graphics-interop\",\"CUDA interoperability with APIs\",\"Direct3D graphics OpenGL Vulkan interop\",\"Use interop documentation for shared graphics resources; check the graphics API and device match.\",\"features\",\"4.22\"],[\"driver-entry-point-access\",\"Driver entry-point access\",\"cuGetProcAddress driver version symbol\",\"Use documented versioned driver entry points when loading dynamically.\",\"features\",\"4.23\"],[\"compute-capabilities\",\"Compute capabilities\",\"5070 Ti Blackwell sm_120 compute_120 architecture warp register shared memory\",\"SYMON reported CC 12.0. For a CMake CUDA source build targeting this GPU use CMAKE_CUDA_ARCHITECTURES=120. This is not a setting for the prebuilt Studio.\",\"appendices\",\"5.1\"],[\"environment-variables\",\"CUDA environment variables\",\"CUDA_VISIBLE_DEVICES CUDA_LAUNCH_BLOCKING CUDA_MODULE_LOADING debug\",\"Read the variable’s effects and scope. This tool does not read or change process environment variables.\",\"appendices\",\"5.2\"],[\"cpp-language-support\",\"C++ language support\",\"C++17 C++20 compiler standard\",\"Check C++ feature availability against both CUDA and the host compiler.\",\"appendices\",\"5.3\"],[\"cpp-language-extensions\",\"C/C++ language extensions\",\"__global__ __device__ __shared__ launch bounds\",\"Look up CUDA qualifiers, launch syntax, and device-specific extensions.\",\"appendices\",\"5.4\"],[\"compile-time\",\"Improving CUDA compilation time\",\"nvcc compile build time architecture flags\",\"Diagnose build times and limit unnecessary compilation targets while preserving required coverage.\",\"appendices\",\"5.5\"],[\"mathematical-functions\",\"Floating-point computation\",\"precision fast math FP32 FP64 numerics\",\"Check numerical trade-offs before enabling faster approximations.\",\"appendices\",\"5.6\"],[\"device-callable-apis\",\"Device-callable APIs and intrinsics\",\"warp shuffle ballot atomic intrinsic\",\"Look up operations usable in device code and check their architecture requirements.\",\"appendices\",\"5.7\"],[\"cuda-cpp-memory-model\",\"CUDA C++ memory model\",\"memory order scope atomics fence\",\"Use the correct ordering and scope for data shared across threads.\",\"appendices\",\"5.8\"],[\"cuda-cpp-execution-model\",\"CUDA C++ execution model\",\"warps threads blocks grid SM occupancy\",\"Read how work maps onto grids, blocks, warps and streaming multiprocessors.\",\"appendices\",\"5.9\"]]")
PROFILE = {
    "host": "SYMON",
    "gpu": "NVIDIA GeForce RTX 5070 Ti",
    "compute_capability": "12.0",
    "native_build_target": "sm_120",
    "cmake_cuda_architectures": "120",
    "evidence": "Recorded nvidia-smi --query-gpu=name,compute_cap --format=csv; not a live hardware query.",
    "source_url": "https://developer.nvidia.com/cuda/gpus",
}
TOKEN = re.compile(r"[a-z0-9]+")
def _record(row):
    slug, title, _, note, group, section = row
    return {
        "topic": slug,
        "title": title,
        "section": section,
        "group": group,
        "url": ROOT + PATHS[group] + slug + ".html",
        "when_to_use": note,
        "compatibility": "Guide reference only. Check the documented CUDA version, OS, and feature prerequisites.",
    }

def search_topics(query: str, group: str, limit: int) -> dict:
    if group not in {"all", *PATHS}:
        raise ValueError("group must be all, features, or appendices")
    if len(query) > 160 or not 1 <= limit <= 12:
        raise ValueError("Use up to 160 query characters and a limit of 1 through 12")
    needle = set(TOKEN.findall(query.casefold()))
    ranked = []
    for row in ROWS:
        slug, title, tags, note, scope, section = row
        if group != "all" and scope != group:
            continue
        if not needle:
            ranked.append((0, row))
            continue
        key = set(TOKEN.findall(f"{slug} {title} {section}".casefold()))
        aliases = set(TOKEN.findall(tags.casefold()))
        score = 4 * len(needle & key) + 2 * len(needle & aliases)
        if query.strip().casefold() in {slug, title.casefold(), section}:
            score += 25
        if score:
            ranked.append((score, row))
    ranked.sort(key=lambda item: -item[0])
    return {"count": len(ranked), "topics": [_record(row) for _, row in ranked[:limit]]}

def get_topic(topic: str) -> dict:
    if len(topic) > 96:
        raise ValueError("Topic must be an indexed slug or section number")
    value = topic.strip().lower()
    for row in ROWS:
        if value in {row[0], row[5]}:
            return {"topic": _record(row), "symon_reference": PROFILE}
    raise ValueError("Unknown CUDA topic; use search_cuda_guide to find an indexed topic.")

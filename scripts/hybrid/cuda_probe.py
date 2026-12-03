"""Compute and verify 256 integer results on the WSL CUDA device using the driver ABI."""
import ctypes as c
import json
import platform
from pathlib import Path

PTX = b"""
.version 7.0
.target sm_75
.address_size 64
.visible .entry symon_check(.param .u64 output) {
    .reg .u32 idx, value;
    .reg .u64 base, offset, addr;
    ld.param.u64 base, [output];
    mov.u32 idx, %tid.x;
    mad.lo.u32 value, idx, 7, 3;
    mul.wide.u32 offset, idx, 4;
    add.u64 addr, base, offset;
    st.global.u32 [addr], value;
    ret;
}
"""


def main():
    if platform.system() != "Linux" or "wsl2" not in platform.release().lower():
        raise RuntimeError("Expected a WSL2 Linux guest")
    path = Path("/usr/lib/wsl/lib/libcuda.so.1")
    api = c.CDLL(str(path))
    void, integer, unsigned, size, devptr = c.c_void_p, c.c_int, c.c_uint, c.c_size_t, c.c_uint64
    kernel = void()
    device, ctx, module, allocation = integer(), void(), void(), devptr()
    version = integer()

    def call(name, types, *args):
        func = getattr(api, name)
        func.argtypes = types
        func.restype = integer
        status = func(*args)
        if status:
            raise RuntimeError(f"{name} returned CUDA error {status}")

    call("cuInit", [unsigned], 0)
    call("cuDriverGetVersion", [void], c.byref(version))
    call("cuDeviceGet", [void, integer], c.byref(device), 0)
    gpu = c.create_string_buffer(256)
    call("cuDeviceGetName", [void, integer, integer], gpu, len(gpu), device)
    name = gpu.value.decode("ascii")
    if name != "NVIDIA GeForce RTX 5070 Ti":
        raise RuntimeError(f"Unexpected CUDA0 device {name}")
    call("cuDevicePrimaryCtxRetain", [void, integer], c.byref(ctx), device)
    try:
        call("cuCtxSetCurrent", [void], ctx)
        call("cuModuleLoadData", [void, c.c_char_p], c.byref(module), PTX)
        call("cuModuleGetFunction", [void, void, c.c_char_p], c.byref(kernel), module, b"symon_check")
        values = (c.c_uint32 * 256)()
        call("cuMemAlloc_v2", [void, size], c.byref(allocation), c.sizeof(values))
        call("cuMemsetD32_v2", [devptr, unsigned, size], allocation, 0xdeadbeef, len(values))
        params = (void * 1)(c.addressof(allocation))
        call("cuLaunchKernel", [void] + [unsigned] * 7 + [void] * 3,
             kernel, 1, 1, 1, len(values), 1, 1, 0, None, params, None)
        call("cuCtxSynchronize", [])
        call("cuMemcpyDtoH_v2", [void, devptr, size], values, allocation, c.sizeof(values))
        if list(values) != [7 * i + 3 for i in range(len(values))]:
            raise ValueError("CUDA buffer differs from the expected result")
        result = {"kernel": "symon_check", "gpu": name, "driver_api_version": version.value,
                  "count": len(values), "correct": len(values), "first": values[0], "last": values[-1],
                  "wsl_kernel": platform.release(), "driver_library": str(path)}
    finally:
        if allocation.value:
            call("cuMemFree_v2", [devptr], allocation)
        if module.value:
            call("cuModuleUnload", [void], module)
        call("cuCtxSetCurrent", [void], None)
        call("cuDevicePrimaryCtxRelease_v2", [integer], device)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

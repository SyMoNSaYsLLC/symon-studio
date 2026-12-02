# Symon engineering standard

Use Yocto as the reference for explicit source revisions, directory ownership, and reproducible tasks. Use the right build system for each project; a Windows application does not need BitBake to meet this standard. See [Yocto's source revision reference](https://docs.yoctoproject.org/ref-manual/variables.html#term-SRCREV).

1. **One home per item.** Put source with its owning component. Keep platform launchers in deploy/, project helpers in scripts/, generated output in the root build/, and machine-specific tools, caches, models, and evidence out of Git. An old copy is not a second source of truth.
2. **Pin inputs.** Record revisions, toolchain and dependency versions, checksums, licenses, target hardware, and configuration. Names like latest and unstated machine setup do not identify a build.
3. **Document tasks.** Every runnable entry point names its working directory, prerequisites, exact commands, inputs, outputs, expected result, known failures and side effects. Document how to stop or roll back anything that starts or changes persistent state.
4. **Prove it.** Keep stdout/stderr, exit status, and artifact hashes for the build and its representative tests. Separate planned, built, smoke-tested, and qualified. Do not claim a reproducible or bit-identical build until the corresponding repeat test passes.
5. **Update together.** Change implementation, docs, pins, tests and links in the same review. Do not move files without updating their consumers. Keep a known-good path until an upgrade passes.

<!-- repo-navigation -->
**Previous:** [documentation index](README.md) · **Next:** [build and qualify a model](../README.md#full-lifecycle-clone-build-convert-serve-verify) · [All routes](../README.md#follow-the-project)

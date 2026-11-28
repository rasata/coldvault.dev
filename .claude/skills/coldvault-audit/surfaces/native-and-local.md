# Surface: native code and native extensions

Read this when the closure ships native code: a C/C++ library, an nginx module, a
PHP C extension, a native Node addon (`binding.gyp`, `.node`), a Python C/Cython
extension, `unsafe` Rust, cgo, or an FFI boundary. For a dependency, the attacker
is whoever controls input the library parses, or the build step itself.

**What counts.**
- A crash proves a memory flaw only when input from outside the library reaches it.
  Do not jump from a crash to code execution, or from a label to corruption.
- The build is code. A `configure`/Makefile/CMake/`config.m4`/nginx `config` that
  runs commands at install is an execution surface in its own right — cross-link it
  to `supply-chain.md` (`native-build-exec`).
- Signing, hardening flags, and the OS are unknown unless the package pins them: the
  flaw is a lead that names them.

## Build-time execution (covered via source mode)

- `binding.gyp` actions/`exec`, Makefile recipes that download or run, a `configure`
  script, CMake `execute_process`, `config.m4`/`config.w32` (PHP), an nginx module
  `config` file with shell. coldvault's native-build detection flags these; read
  what each command does and where it fetches from.

## Memory and integers (code that parses input)

- A length, index, or offset from the input used to size or address a buffer, with
  the check missing, done on a different value, or done before an addition that
  overflows. Check **every caller** of the function, not just the exported one.
- An integer that wraps, truncates on a narrowing cast, or changes sign, then sizes
  an allocation or a copy.
- Use-after-free, double-free, a view kept after its buffer moved; shared state read
  and written by two threads with no lock.
- An FFI boundary where one side passes a pointer and a length and the other trusts
  the length; struct layouts or enums that differ between the two sides.

## What the extension exposes

- A native function reachable from the high-level API with attacker-controlled
  arguments (a parser, a codec, a crypto primitive, a path handler).
- An nginx module directive or handler that trusts a request field (header, URI,
  body length) before bounds-checking.
- A PHP extension function callable from userland that maps a user value straight to
  a C buffer operation.

**Start from the exported, input-facing functions**, then walk inward to the first
buffer or allocation sized from that input, and check the bounds at the last moment
before the access.

**Prove it statically.** coldvault does not compile or fuzz the untrusted subject.
Point to the source line where an unchecked length reaches the buffer op, and name
the exported entry point that feeds it. Recommend the maintainer's own fuzz target
or `-fsanitize=address,undefined` as the definitive check — do not run it here.

**Kinds:** `memory-corruption`, `integer-overflow`, `use-after-free`,
`buffer-overflow`, `ffi-length-trusted`, `native-build-exec`, `race-condition`,
`path-traversal`, `unsafe-rust`.

Adapted in part from the security-audit skill of Cloudflare (MIT) via CybeDefend —
see [NOTICE](NOTICE).

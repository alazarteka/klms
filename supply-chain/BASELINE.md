# Cargo-vet baseline

`safe-to-run` is required for normal and development dependencies, including
build scripts and procedural macros. It covers unexpected build/runtime effects,
not correctness, memory safety, or independent cryptographic validation.

The store retains exact-version exemptions, including older versions used as
anchors for delta audits. Exemptions are trust debt, not audits. Do not advance
or add one without recording the decision here; prefer a full or delta audit
and remove unused exemptions.

Run `scripts/supply-chain.sh deny` and `scripts/supply-chain.sh vet` before
compiling a changed dependency graph. Both tools are pinned and checksum-verified.
`make supply-chain` runs both, and `make check` runs them first, so it needs
network access and a platform with pinned tool hashes.

## Pending owner review

The five shipping crates first listed here (`ureq` 3.4.2, `ureq-proto` 0.6.4,
`base64` 0.23.1, `utf8-zero` 0.8.1, `rustls-platform-verifier` 0.7.1) were
reviewed on 2026-10-17 and now carry `safe-to-run` audits in `audits.toml`
instead of exemptions. Each audit note states what was read, the side effects
found (proxy environment variables in ureq; read-only system CA bundles on
Linux and OS trustd network fetches on macOS for the verifier), and what was
only grepped. Reviewer: `@alazarteka` (prepared by Claude Code).

The following 14 exact versions are temporary exemptions, not certifications.
Owner review is outstanding: inspect the source at the locked checksum, enabled
features, build scripts, process/filesystem/network effects, and upstream origin;
then replace each exemption with an audit or record an explicit retention decision.
“Shipping” covers Apple ARM64 and Linux musl, plus the Linux GNU CI host.
Android/JNI crates below are in the lockfile but are not compiled on those targets.

| Crate | Version | Why present / reachability | Review focus |
| --- | --- | --- | --- |
| rustls-platform-verifier-android | 0.2.0 | Verifier Android backend; not shipping | Bundled Android code and trust calls |
| jni | 0.22.4 | Verifier Android JNI; not shipping | Native calls and class loading |
| jni-macros | 0.22.4 | JNI proc macros; not shipping | Compile-time effects and generated code |
| jni-sys | 0.4.1 | JNI FFI; not shipping | Native bindings and build behavior |
| jni-sys-macros | 0.4.1 | JNI binding proc macros; not shipping | Compile-time effects and generated bindings |
| combine | 4.6.8 | JNI parser; not shipping | Parsing and enabled features |
| simd_cesu8 | 1.2.0 | JNI text conversion; not shipping | Build probes and SIMD conversion |
| simdutf8 | 0.1.5 | simd_cesu8 dependency; not shipping | SIMD dispatch and side effects |
| rustc_version | 0.4.1 | JNI macros/SIMD version probe; not shipping | Compiler execution and environment use |
| semver | 1.0.28 | rustc_version parsing; not shipping | Pure parsing and side effects |
| walkdir | 2.5.0 | JNI directory traversal; not shipping | Filesystem scope and symlink handling |
| same-file | 1.0.6 | walkdir file identity; not shipping | Filesystem access and platform calls |
| winapi-util | 0.1.11 | walkdir/same-file Windows branch; not shipping | Windows filesystem/handle operations |
| webpki-root-certs | 1.0.9 | Verifier wasm32 roots; not shipping | Root-certificate provenance and generation |

`rustls` is now pinned directly to select ring/std/tls12 for ureq;
it retains its existing exact-version exemption, so is not a new pending entry.
On 2026-10-17 the pin and exemption moved from 0.23.45 to 0.23.46 for
RUSTSEC-2026-0346, 0347, 0348 and 0349. This is a carry-over, not an audit:
the 0.23.45..0.23.46 source diff was not inspected. Reviewer: pending
`@alazarteka` (prepared by Claude Code).
The direct pin is not a new audit. ureq's `rustls-no-provider` feature avoids
its default webpki-roots bundle; shipping verification uses platform trust.

## Workflow actions

On 2026-10-20 CI added `actions/cache` v6.1.0 at commit
`55cc8345863c7cc4c66a329aec7e433d2d1c52a9` (tag resolved against
github.com/actions/cache; released 2026-06-23). It is a first-party GitHub
action, like the `actions/checkout`, `upload-artifact` and `download-artifact`
pins already in use. Only `ci.yml` uses it, through the top-level action (the
toolchain cache) and its `restore` and `save` sub-actions from the same
commit (the build cache, saved only on pushes to `main`). The build cache
holds the Cargo registry and `target/`, minus cargo-deny's advisory
database, and `release.yml` stays uncached so published binaries always come
from a clean build. Reviewer:
`@alazarteka` (prepared by Claude Code).

## 2026-11-20 security maintenance

Resolved the two remaining `cargo-deny` advisories via delta audits rather than
new exemptions:

- `rusqlite` `0.40.2 -> 0.41.1` and `libsqlite3-sys` `0.38.2 -> 0.39.1`: fixes
  `RUSTSEC-2026-0459` / `CVE-2026-119375` (bundled SQLite updated to 3.54.1).
  `rusqlite` 0.41 requires Rust 1.89, so `rust-toolchain.toml`, `Cargo.toml`,
  `README.md`, and CI/release workflows moved from Rust 1.86.0 to 1.89.0.
- `rustls-webpki` `0.103.14 -> 0.103.16`: fixes `RUSTSEC-2026-0382` (rejects
  distrusted emSign intermediates). The `0.103.14` exemption stays in
  `supply-chain/config.toml` only as the anchor for the `0.103.14 -> 0.103.16`
  delta audit.

Reviewer: pending `@alazarteka`.

## 2026-12-04 url security maintenance

`url` 2.5.9 fixes the `Url::origin()` stack overflow in RUSTSEC-2026-0592
and requires `form_urlencoded` 1.2.3. The `safe-to-run` delta audits in
`audits.toml` cover both upgrades. The `url` 2.5.8 and `form_urlencoded`
1.2.2 exemptions remain only as anchors for those audits; neither exemption
advances.

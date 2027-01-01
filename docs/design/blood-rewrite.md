# Design: klms in Blood, built from extensions

Status: proposal, 2027-01-01. Nothing here is built yet. The evidence comes from
three checks run against Blood 0.0.30 (section 3).

## 1. Recommendation

Rewrite klms in Blood as a small read-only core plus extensions. The library,
the CLI, video download, an MCP server and a native UI are all extensions.
Blood's main advantage is enforcement. Each function lists the services it
uses, and each package lists the authority it may create. So the compiler
proves what an extension can do: an extension handed only the listing service
cannot reach the network, see cookies, or open a page that marks an activity as
viewed. Rust can only promise that by convention.

Go ahead only in stages, each with a gate. Keep the Rust klms as the released
binary until the Blood build passes the same contract tests (section 7). The
checks found three gaps that must be closed first: the HTML tree builder, two
SQLite features, and HTTP proxies. Two more are small: the SEED cipher and the
flag-tree export. No finding kills the idea. One check the design depends on
can only run on your machine: a real KAIST sign-in over Blood's TLS (section 8,
gate 0).

The extension design is most of the value, and about 80% of it is
language-independent. If Blood's churn later proves too costly, the same
package map still carries over to Rust, where "an extension cannot reach the
network" becomes a reviewed convention instead of a compile error.

## 2. Terms

- **Service**: a Blood interface a function declares in `needs { ... }`. A
  call to a function that needs a service compiles only where that service is
  in scope.
- **Layer**: an implementation of a service, installed with
  `provide { Layer } { ... }`. Any package may write one.
- **Caps**: a package's declared authority (`.Fs`, `.Net`, `.Process`, `.Env`,
  `.Tty`, `.Clock`, `.Random`, `.Db`, ...), set in its `package.blood`. A
  package with `caps: []` cannot create file, network or process access
  itself. It can still use a service that its caller passes in through
  `needs`. Blood documents this (`docs/guide/packages.md:29`). Both rules
  matter here.
- **Boundary function**: a function in the host whose `needs` row is exactly
  what an extension is allowed. The extension is called only from there, so
  anything extra it asks for fails `blood check`.
- **Today**: the Rust klms at `005665a`.

## 3. What the checks found

All runs used Blood 0.0.30 on x86-64 Linux. Scripts and outputs are in the
session scratchpad, not the repo. They contain no KLMS data.

**HTML tree building (measured).** I dumped the element tree of 89 documents
with html5ever (today's parser, via `scraper 0.23.1`) and with Blood's `html`
package, then diffed them. The documents were 72 HTML snippets extracted from
klms's own tests, the 3 localized fixtures, and 14 handwritten misnested cases
of the kind WYSIWYG editors produce in notice bodies.

- 73 of 89 trees were identical. All 75 test and fixture documents parsed
  without error.
- All 4 differences in klms's own fixtures have one cause: Blood does not
  insert the implied `<tbody>`. No current selector depends on it, but any
  future `table > tr` selector would.
- The 14 adversarial cases showed where Blood's builder is simpler than
  WHATWG HTML5:
  - **Misnested formatting** (`<b>a<p>b</b>c</p>`): text lands under a
    different parent. The full text is preserved.
  - **Nested `<a>`**: it nests the links instead of closing the outer one.
  - **Nested `<form>`**: it keeps the inner one.
  - **Foster parenting**: stray text inside `<table>` stays in the table.
  - **`<template>`**: its contents are parsed as live children, so
    `.course-content li.activity` would match a templated activity that
    html5ever hides. That is a phantom activity.
  - **`<noscript>`**: its contents are parsed as markup, where html5ever
    (scripting on) keeps them as text. That yields extra links.
- `html` has no CSS selector engine. klms uses 29 selectors, drawn from a
  small subset: tag, class, id, `[attr]`, `[attr=v]`, `[attr*=v]`,
  descendant, `>`, `,` lists and `:first-child`.

**SQLite (measured).** `bsqlite` is Blood's pure-Blood SQLite. I created a
real schema-2 library with today's binary (`klms library status`) and added
English and Korean search rows with Python's `sqlite3`.

- bsqlite accepts all 22 non-FTS schema objects, including the
  `subject_history` view.
- It **rejects the library at open** (`Error.Unsupported`) because it lacks
  FTS5 `UNINDEXED` columns. `search_documents` uses three of them.
- With `UNINDEXED` removed in a copy, it **fails klms's search query** because
  it lacks FTS5 `snippet()`. It has `bm25`.
- With both worked around, the rest matched real SQLite:
  - klms's exact search SQL (prefix `"compil"*`, Korean `"컴파일러"*`,
    `NULLIF`, the `EXISTS` join) returned the same rows.
  - A transactional insert from Blood passed real SQLite's
    `integrity_check` and FTS5 `integrity-check`, and was found by a real
    SQLite `MATCH`.

So existing libraries need two bsqlite features before the library extension
can open them.

**Extension mechanics (measured).**
- A three-package workspace ran: a core with `caps: []` declaring `Listing`
  and `Open` services, a `library` extension using `Listing`, and a CLI
  that provides a fixture layer.
- An extension that also called `core.Open` was refused at the boundary
  (`service_wiring: this call needs core.Open`).
- In the capability survey, a `caps: []` package that tried to create file
  or FFI access was refused ("package does not declare capability `.Fs`").
- `@derive(std.Json)` kept field order.

**Capability survey (read in source, partly run).**

| Need | Blood today | Gap |
|---|---|---|
| HTTPS, manual redirects, own cookie jar, form POST, streamed bodies, byte caps, stall and overall timeouts | `http` package (ran against loopback) | none |
| TLS | `tls.awslc` (AWS-LC over FFI) | AWS-LC downloads at build time from `anoma.ly`, hash-pinned; not run here |
| `SSL_CERT_FILE` | `std.sys.TlsRoots`, `RootSource.Pem` | we read the variable ourselves |
| `HTTPS_PROXY`, `NO_PROXY` | absent | write a CONNECT tunnel, or drop it |
| HTML parse | `html` (tolerant) | tree-builder rules above, selector engine |
| SQLite with FTS5 | `bsqlite` | `UNINDEXED`, `snippet()` |
| SHA-256 | `std.crypto.sha256` (unaudited) | no audited plain digest; fine for content IDs |
| SEED-CBC (KAIST SSO password field) | absent | about 350 lines, checked against KISA vectors |
| Keyring helpers, ffmpeg | `std.sys.spawn_io`, `timeout`, `abort` (ran) | none |
| 0600 files, 0700 dirs, exclusive create, hard links, lstat, XDG | `std.sys.Fs` (ran) | file owner uid not on `Stat` (needed by the stale-file sweep) |
| Hidden prompt, TTY detection | `std.sys.Tty.prompt_no_echo`, `is_tty` | none |
| Subcommands, env, conflicts, completions | `@derive(cli.Command)` (ran) | `klms spec` needs arg help and kind, which are private in `cli.Spec` |
| JSON, time (+09:00) | `std.json`, `std.time` (ran) | none |
| Fake fs, clock, network in tests | `MemFs`, `Clock.Test`, `std.sim.SimNet`, `http.TestServer` | none |
| Native UI | `ui`: Elm-style, macOS and Linux | Linux needs Vulkan and wgpu; no Linux IME |
| Runtime plugins | no dylib loader, no wasm host, no trait objects | by design: out-of-process only (section 5) |

## 4. Architecture

### Principles

1. **Authority is a service, never ambient.** Credentials, network and the
   session file live in one package. Everything else receives narrow services.
2. **Side effects are in the types.** Today's safety section says some reads
   make KLMS record views, and some refresh the session timer. Each class gets
   its own service, so a signature shows, and the compiler checks, whether a
   call can mark something viewed.
3. **Parsers are pure.** HTML bytes in, typed records or a shape error out, no
   services. They are fuzzable and testable against fixtures.
4. **One data model.** The same `@derive(std.Json)` records feed the CLI
   JSON envelope, human output, the MCP server and the UI. `schema_version`
   versions the model, not any one frontend.
5. **Read-only by construction.** No service has a write operation. The only
   POSTs are the fixed AJAX allowlist and the SSO exchange. Requests are built
   from typed endpoints (`ReadEndpoint`), never from strings.

### Packages

```text
klms/                       workspace.blood
  core/        caps: []     model, refs, errors, time, endpoint policy types,
                            selectors, parsers, service declarations, fixture layers
  source/      Net Fs Env Clock Random Tty Process
                            the live layers: transport, SSO, SEED, session
                            store, keyring. The only package that sees cookies.
  library/     Fs Clock Random Db
                            corpus: observation, curation, search (bsqlite).
                            Needs core services; never Net, never Session.
  videos/      Net Fs Process
                            Panopto LTI handoff, HLS, ffmpeg remux. Its own
                            host allowlist; receives only KLMS cookies scoped
                            to callback origins, through a core service.
  update/      Net Fs Process
                            release check and self-install (GitHub only).
  cli/         Stdio Env Tty  binary `klms`: grammar, help, JSON envelope,
                            human rendering, the boundary functions.
  mcp/         Stdio          `klms serve`: the core services over MCP on stdio.
  ui/          (later)        native app over the same services.
```

Dependencies point one way: every extension depends on `core`, and only `cli`
(or another distribution, such as `ui`) depends on `source` to provide the live
layers. `core` depends on nothing with authority.

### The core services

| Service | Operations (today's commands) | KLMS side effect |
|---|---|---|
| `core.Listing` | dashboard, courses list/resolve, course page, activities, assignments, quizzes, calendar, notices and board lists, videos list, grades, attendance | none recorded |
| `core.Open` | `show` commands, resource detail, board post, library detail fetches | may record views or completion; quiz views may process expired attempts |
| `core.Files` | pluginfile bytes as a bounded stream | download only |
| `core.Session` | time-left, extend | refreshes the session timer |
| `core.Raw` | `request get` on allowlisted endpoints | as `Open` |

Each operation returns records plus completeness:
`Page<T> { items, complete, source_complete, warnings }`. That is today's
`meta` data, moved into the model so every frontend gets it. Errors are one
closed enum that maps to today's codes and exit statuses. The live layers are
`source.Live` for all five services. The fixture layer `core.Fixture`, serving
a synthetic site, is what every extension's tests and third-party developers
use.

Login (`auth login/logout/forget`) is not a core service. It belongs to
`source` and is exposed only to distributions that choose to offer it: the CLI
and the UI. An MCP client can never trigger a login.

### How the CLI composes extensions

Blood has no trait objects, so there is no runtime registry. Each extension
exports a `@derive(cli.Command)` enum and a `run` function. The `cli`
distribution has one root enum with a variant per extension and one `match`.
Adding an extension means adding a dependency, a variant and a match arm. Each
arm calls that extension through a boundary function whose `needs` row is its
grant:

```text
fn run_library(cmd: library.Command) -> Reply
    needs { core.Listing, core.Open, core.Files, library.Store }
```

`library.Store` is a narrow service over the library's own directory: open
database, publish object, read object. The library is handed that, not general
`std.sys.Fs`, so it cannot read the session file even though its package holds
`.Fs`. This pattern is the rule: caps bound what a package could create, and
boundary services bound what it is given.

## 5. Extension tiers

1. **Compiled extensions: the primary path.** These are Blood packages in the
   workspace, or dependencies pinned in `package.lock`, assembled by a
   distribution. Library, videos, CLI, MCP and UI are all of this kind. They
   are typed, have no overhead, and are checked at compile time as described
   above. This is in-process and trusts the compiler, not memory isolation, so
   it is for code we review or pin.
2. **Out-of-process extensions: for third parties and other languages.** `klms
   serve` exposes the core services as MCP tools over stdio, using Blood's
   `mcp` and `mcp.stdio`. Flags choose what each connection gets, for example
   `--allow listing,files`. The host keeps credentials; the plugin gets JSON.
   The versioned contract is klms's own `schema_version`, not Blood's ABI.
   Plugin authors are therefore insulated from Blood's pre-1.0 breakage, and an
   agent gets a real MCP server for free.
3. **Rejected for now:**
   - **Dynamic libraries:** there is no public loader, no stable ABI before
     1.0, and a loaded library would have full process authority, cookies
     included.
   - **WebAssembly:** there is no host runtime.
   - **Embedded Lua:** the `lua` sandbox exists and has step and memory
     limits, but it is early and adds a second language. Tier 2 covers the
     same need. Reconsider it for user-written rules such as "notify when a
     notice mentions the exam".

## 6. Mapping from today

| Today (`src/`) | Becomes | Notes |
|---|---|---|
| `models`, `reference`, `date`, `error`, `safe_url`, `url` | `core` | Refs and the error-code table move unchanged |
| `parse/*` | `core` (pure) | Plus `core.select`, the 29-selector subset, and the tree-builder fixes below |
| `client/policy.rs` | `core` (types) | Allowlist as `ReadEndpoint` and typed redirects |
| `client`, `http`, `auth/*` | `source` | SEED-CBC written in Blood; keyring through helper programs as today |
| `course_pages` | `core` + `source` | Paged merge logic is pure; fetching is a service call |
| `corpus/*`, `private_fs`, `digest` | `library` | `library.Store` boundary service; schema stays v2 |
| `client/panopto`, `client/stream`, `commands/videos` | `videos` | Separate host policy, as today |
| `update` | `update` | |
| `cli`, `spec`, `output`, `commands/*` | `cli` | Human rendering is a pure `Render` per model type |

## 7. Verification

- **The Rust binary is the oracle.** Today's integration tests drive the
  binary against a loopback fixture server. Port those scenarios into
  language-neutral transcript files: request expectations, canned responses,
  expected JSON. A runner plays each transcript against both binaries and
  diffs their JSON. This becomes the conformance suite third-party frontends
  can also run. The gate for replacing the Rust release is 100% of
  transcripts identical, apart from listed, reviewed differences.
- **The parser oracle.** Keep the tree-dump harness from section 3. It
  becomes a dev-only check: html5ever golden dumps for every fixture, plus
  property tests that generate misnested markup and compare against goldens
  produced offline. This is how the tree-builder fixes are proven.
- **The library oracle.** For each schema migration test, open a library
  created by the Rust binary, run the library suite, and check the file with
  real SQLite's `integrity_check`.
- **Inner loop.** `blood test` on the edited package runs in 0.6 to 1.7 s
  (measured on a small probe). Run the conformance transcripts for a phase
  only at its gate.

## 8. Phases and gates

Each gate names the result that stops the project.

0. **Live sign-in spike (needs you; guessed at under an hour of your time).**
   A small Blood program (guessed at 200 lines) over `tls.awslc` performs the KAIST SSO exchange with SEED,
   fetches the dashboard, and parses the course list. I write it and test it
   against the fixture server here; you run one script with your account.
   **Kill:** AWS-LC won't build on your machines, or KAIST's SSO rejects the
   Blood client for a reason that can't be fixed in the client.
1. **Core.** Model, refs, errors, selector engine, tree-builder fixes
   (implied `tbody`, `template` isolation, `noscript` as text, the nested
   `a`/`form` rules, formatting-element reconstruction, foster parenting), all
   parsers, and the fixture layer. **Gate:** all parser fixtures match today's
   output; the tree oracle passes. **Kill:** the tree builder can't reach
   html5ever parity on the fixtures without a full WHATWG rewrite of more than
   about 4k lines. We would then own an HTML parser, which is worth stopping
   to reconsider.
2. **Source and remote commands.** Transport policy, SSO, session store,
   keyring, and `cli` for every remote command. **Gate:** the remote
   transcripts are identical.
3. **Library.** After bsqlite gets `UNINDEXED` and `snippet()`. **Gate:** it
   opens Rust-created schema-2 libraries, the library transcripts are
   identical, and the integrity check passes. **Kill:** bsqlite corrupts a
   library under the crash tests (`std.sim` disk-cut sweep).
4. **Videos and update.** **Gate:** the video transcripts pass, and a real
   download with remux works on your machine.
5. **`klms serve` (MCP), then the UI.** Then the release switch: Blood
   binaries replace Rust, and `AGENTS.md`, `Makefile` and CI change to Blood
   checks.

## 9. Decisions for you

1. **Upstream or fork for Blood gaps.** The tree-builder rules, the two
   bsqlite features, `Stat` owner uid and public `cli.Spec` fields belong in
   Blood itself. I recommend sending them upstream, carrying local patches only
   while a PR is open. Otherwise klms forks pre-alpha packages and owns their
   migrations.
2. **Proxies.** The contract promises `HTTPS_PROXY`/`NO_PROXY`. I recommend
   keeping the promise with a CONNECT tunnel in `source` (about 300 lines,
   guessed) rather than breaking the contract.
3. **Supply-chain policy.** `cargo deny`/`vet` have no Blood equivalent.
   Proposal:
   - Pin the Blood toolchain in `package.blood`.
   - Commit `package.lock`.
   - Grant each dependency explicit caps. Blood already refuses an
     unapproved grant: `blood pkg add bsqlite` stopped until the caps were
     listed.
   - Record each grant and the AWS-LC archive hashes in
     `supply-chain/BASELINE.md`.
   - Review every toolchain bump's migration notes.

   That replaces today's policy, so it is your call.
4. **Churn budget.** Blood releases have carried 3 to 19 breaking changes each
   (v0.0.27 to v0.0.29). Expect a `blood rewrite --to` migration with each
   toolchain bump. I recommend bumping deliberately, never automatically.

## 10. Cost and risk

Today is 20.4k lines of Rust in `src/` and 4.5k in `tests/`. I haven't
measured a port rate yet, so I won't quote a total. Phase 1 gives the first
real rate, and I'll estimate from that. The gap work outside the port itself
is guessed at 3 to 6k lines:
- selector engine: 400 to 600
- tree-builder fixes: 1 to 3k
- SEED-CBC: about 350
- CONNECT proxy: about 300
- bsqlite features: unknown until I read its FTS5 code

Main risks, in order:
1. Young foundations: HTTP, SQLite and the HTML parser are all new
   implementations. The oracles in section 7 exist for this reason.
2. Release churn.
3. AWS-LC arriving as a prebuilt download, which changes today's
   audit-from-source posture.
4. Ownership-checker soundness fixes still appear in release notes. Blood's
   memory-safety guarantee is weaker than Rust's `forbid(unsafe_code)` today.

# klms in Blood

A read-only command-line program for KAIST KLMS, built as a small core that front ends and
extensions sit on. It is written for Blood 0.0.30, which `workspace.blood` pins. It starts fresh: it
owes nothing to the Rust klms, not its `library.db`, its version number or its exact wording.

## State

| | |
|---|---|
| Works, run against an emulated KLMS | sign-in (password, email or SMS code, Easy Login, new device), session status and extension, dashboard, courses, assignments, quizzes, calendar, boards, notices, files and downloads, grades, attendance, today, upcoming, doctor, raw preview |
| Untested | real KAIST, and macOS (see "Before it can replace the Rust klms") |
| Left out on purpose, each a later extension | the SQLite library, videos, self-update, a graphical UI |

## Packages

```
            bin/klms (TLS)     bin/loopback (tests)
                      \         /
                       klms.app            the distribution: grammar, wording, which extensions
                      /    |    \
           klms.agenda     |     klms.live    network, KAIST sign-in, files on disk
                      \    |    /        \
                  klms.shell   |          seed    the cipher KAIST's login page uses
                           \   |
                            klms              the core: model, refs, services, parsers, operations
```

| Package | May touch the computer? | Owns |
|---|---|---|
| `klms` | no | What KLMS has and how its pages are read. Every selector lives in `klms.parse`. |
| `klms.live` | files, network, helper programs | Requests and redirects, cookies, sign-in, saved session and login, password storage, downloads. |
| `klms.shell` | no | How an answer is shown: JSON envelope, tables, shared arguments. |
| `klms.agenda` | no | `today` and `upcoming`. The first extension, and the example to copy. |
| `klms.app` | as `klms.live`, plus terminal and environment | The command grammar, and what each command says. |
| `seed` | no | SEED-CBC encryption with ANSI X9.23 padding. |

"No" is enforced: those packages declare `caps: []`, so `blood check` refuses any code in them that
opens a file or a connection.

## Services: the seam everything plugs into

The core never fetches anything. It asks for one of five services, each one kind of access
(`klms/services.blood`):

| Service | Lets you | Side effect on KLMS |
|---|---|---|
| `Listing` | read pages that only list | may keep the session alive |
| `Opening` | open one assignment, quiz or post | may record a view |
| `Session` | read or extend the session timer | keeps the session alive |
| `Files` | download into a new file | may record a view |
| `Raw` | preview any permitted address | may record a view |

An operation names what it uses: `klms.assignments(course) needs { Listing }`. Calling it where
`Listing` is not provided does not compile. `klms.live.Portal` provides all five over the network;
tests provide prepared pages; a UI or an offline library would provide them its own way, and every
operation works unchanged.

Two more services belong to `klms.live`: `Wire` (send one request, never follow a redirect) and
`Prompt` (ask the person something). Sign-in needs only those plus files, so a window can ask the
questions instead of a terminal.

## Extensions

An extension is a package with `caps: []` that exports functions over core services, and, if it has
commands, a `cli.Command` type for its arguments. `klms.agenda` is 158 lines. To add one:

1. Write the package. It depends on `klms`, and on `klms.shell` if it prints.
2. In `klms.app`, add a variant to `Verb` holding its argument type.
3. In `app/extensions.blood`, add a function that calls it. That function's `needs` is the grant: if
   the extension asks for more than is written there, the program stops compiling.
4. Add a line to `answer` in `app/commands.blood`.

Both halves were checked by breaking them: making `klms.agenda` ask for `Opening`, and making it open
a file, were each refused by `blood check`.

Extensions are chosen when the program is built. There is no loading at run time: Blood has none
that keeps these guarantees, and a downloaded plugin could read grades with nothing to stop it. Someone
who wants a different set writes another small `app`.

How the left-out parts would fit:

- **Library.** A package with the database capability that fills itself through `Listing` and `Opening`,
  and a layer that provides `Listing` back from disk. Existing commands then work offline.
- **UI.** A second front end beside `klms.app`. It uses the operations and provides its own `Prompt`.
- **Videos.** Needs its own service, because recordings live on other hosts that must never see KLMS
  cookies.

## Rules that hold everywhere

- Read-only. `klms/endpoint.blood` lists the addresses that may be requested, and redirects are checked
  again. Nothing submits, posts, starts a quiz or records attendance.
- KLMS cookies go to KLMS only. During sign-in, only KLMS and KAIST's sign-in server are contacted.
- A page that no longer looks as expected is an error, not an empty list. A list KLMS itself cut short
  says so.
- Secrets are never arguments, and never appear in output. Saved files are readable only by their
  owner. A plaintext password file needs explicit consent.
- A password KAIST refused is not sent again; repeated failures lock the account.

## Proxies

On some networks a program may not connect to the internet directly. `HTTPS_PROXY` names a machine
that does it for you. klms asks that machine, "connect me to klms.kaist.ac.kr:443", and then speaks TLS
through the open pipe, so the proxy learns the host's name but cannot read the traffic. `NO_PROXY`
lists hosts to reach directly. Company and campus networks use this, and so do the sandboxes cloud
agents run in.

The Rust klms gets this from its HTTP library. Blood's has no proxy support, so `live/proxy.blood` and
`live/dial.blood` do it, in about 150 lines. They read `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` in
either case, with an optional login. Only `http://` proxies are supported. A setting that cannot be
used is an error, never silently skipped. If nobody needs it, delete `live/proxy.blood` and the proxy
half of `live/dial.blood`.

## Before it can replace the Rust klms

**It has to sign in to the real KAIST once.** So far it has met only the emulator, and it has never run
on macOS, where passwords go through the system keychain.

**Blood 0.0.30 speaks TLS 1.3 only.** On 1 January 2027 both KAIST servers accepted TLS 1.3. If one ever
stops, klms cannot connect; the fix would be another layer for the `http.Tls` service, over a TLS library
that also speaks 1.2, and nothing else would change.

**Part of the TLS path is new and unaudited.** Blood has two TLS implementations. klms uses the one over
AWS-LC, Amazon's C library, which does the encryption and decides whether a certificate is good; Blood's
authors recommend it "for real apps". It does not use `tls.Unaudited`, the one written in Blood. What is
still new: Blood's wrapper around AWS-LC (about 4,100 lines), the code that loads the trusted
certificates, its HTTP client, and the SEED cipher in `seed/` that KAIST's sign-in form needs inside the
encrypted connection. Blood's own ownership checker also has known gaps. `make tls-check` tests what
matters most here: nothing is sent to a server that cannot prove it is KAIST.

**Passwords are not wiped from memory.** The Rust klms overwrites them after use; Blood's strings offer
no way to. They go when the program exits, normally within seconds.

Easy Login avoids most of this: no password goes through klms at all.

## How it is tested

- `make check`: type check, lint, 88 tests, and the proxy handshake against a stand-in proxy.
- `make compare REFERENCE=../target/debug/klms` runs 213 cases with two programs against an emulated
  KLMS and KAIST sign-in (`emulator/`), and compares output, exit status, every request sent, and every
  file written with its permissions. Any earlier build of this program serves as the reference too, so
  the cases outlive the Rust version.

- `make tls-check` (Linux) runs the real program with its TLS in a network that leads nowhere else, where
  the two KAIST names are stand-ins. Four kinds of sign-in, listing and a download work, directly and
  through a proxy. The sign-in server's cookie never reaches KLMS, nor the reverse. Certificates from an
  unknown authority, for another host, or expired are refused before anything is sent.

The emulator was written from the Rust source and its synthetic fixtures. It shows that the two
programs agree, not that either still matches today's KLMS.

Measured against the Rust klms: 199 of 213 cases are identical. The other 14:

| Cases | Difference |
|---|---|
| 3 | `videos list` is not in this program |
| 3 | wording of refused arguments |
| 3 | wording for a damaged file or an invalid base URL |
| 2 | wording when a server closes the connection early |
| 1 | a refused sign-in step is named, so that a failure at KAIST can be placed |
| 1 | the version number |
| 1 | a JSON preview keeps KLMS's key order instead of sorting it |

Other known differences: text inside `<template>` and `<noscript>` is never read; a course whose first
link is only an icon is kept; relative links are resolved against the page they are on.

The HTML parser was compared with the Rust one on 89 documents: 73 gave identical trees. Of the 75 that
come from klms's own tests, 5 differ, each by a missing implied `<tbody>`, and no selector here depends
on one. The rest were deliberately broken markup.

## Dependencies

Only Blood's own packages, pinned by `toolchain` and `package.lock`. `tls.awslc` links C code and is
reachable only from `bin/klms`. The two grants in `workspace.blood` are what `http` itself needs.

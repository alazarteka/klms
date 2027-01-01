# klms in Blood

Read-only toward course data: no submitting, posting, quiz starts or attendance, and no browser
automation. `docs/DESIGN.md` has the package map and how to add an extension.

Blood is pinned to 0.0.30. Run `blood guide` for the language and `blood guide list` for its topics.

- Selectors and page rules go in `klms` under `klms.parse`; network, sign-in and disk in `live`; the
  grammar and wording in `app`; an extension in its own package with `caps: []`.
- Say what a function may reach in `needs`. Never widen `caps`, `grants` or a `needs` in
  `app/extensions.blood` just to make something compile.
- Run `make check` before finishing. For a change to any command, also run `make compare` against the
  build from before the change. For a change to sign-in, the network or the toolchain, also run
  `make tls-check` (Linux).
- Never commit KLMS pages, cookies, grades or other data from a real account. Parser changes need a
  synthetic page in a test.
- Do not run the emulator or `make compare` on macOS: `auth forget` would clear the real keychain.

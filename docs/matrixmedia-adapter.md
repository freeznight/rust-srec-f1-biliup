# Experimental MatrixMedia / Douyin adapter

This development adapter is an independently written transport boundary for a
**separately installed, compatible MatrixMedia client**; neither the client,
modified vendor code, binaries, platform credentials nor private content are
included. The standard upstream client alone has not been verified to expose
the tested dual-cover and declaration evidence. Do not treat this as
out-of-the-box Douyin support. Upstream: [MatrixMedia](https://github.com/hanliang97/MatrixMedia) and [CLI documentation](https://github.com/hanliang97/MatrixMedia/blob/main/docs/cli.md). Current upstream documents both cover arguments and accounts/stats commands; login state or a group key alone does not prove the platform identity or installed-client cover behavior.
The current implementation has only mocked transport tests.

The client adapter is deliberately unavailable as a live-send CLI. A future
local integration must provide all of these before any explicitly authorized
submission can start:

1. Exact audited executable SHA-256 and a private account selector.
2. A trusted **independent authenticated-account/capability verification
   callback**, verifying the actual signed-in account ID, selector-to-snapshot
   binding, exact installed client, dual 3:4/4:3 covers, and truthful
   outside-repost declaration support. Merely reading a phone-named directory,
   cached works.json or display name is not sufficient.
3. An exclusive session lease across GUI and CLI. The callback and lease are
   mandatory, not invented defaults. The integration needs to verify this
   locally; there is currently no bundled concrete implementation.

Use the existing catalog review workflow and prepare a private manifest
including the accurate source in the reviewed caption. The only implemented
declaration option in this adapter is **outside repost**, and must accurately
reflect the actual source. If that is not applicable, do not use this adapter.
No declaration, original, or inside-repost modes are silently substituted.

```powershell
python -X utf8 publish_contract.py --catalog "D:/Catalog/catalog.sqlite3" --media-root "D:/ClipWork" --version "<version-id>" --platform douyin --account "<verified-account-id>" --source "https://example.com/authorized-source" --douyin-declaration repost_outside
```

The existing publication contract verifies and stages exact video, 3:4 upright
cover and 4:3 landscape cover bytes. The test client protocol is
`cli stats-sync -p dy --phone ... --json` and
`cli publish -p dy ... --cover ... --horizontal-cover ... --cs repost`.
Only a client which the integration independently validated for this protocol
can be used. The account selector is private (command-line arguments may be
visible to local process inspectors), not stored in this repository.

The adapter verifies an actual freshly rewritten inventory, refuses a
matching existing title, and requires a single newly appearing creator work
ID with the matching title, plus affirmative compatible-client evidence for
both cover selections and source declaration. A timeout, stale cache, missing
horizontal cover confirmation, unexpected return code or ambiguous work ID
remains unknown, never automatically retried. The known work ID can be checked
through a fresh account-bound read-only inventory.

**Cover selection is not remote-image verification.** The creator inventory
does not contain independent source/remote cover or anonymous playback
evidence. Consequently reconciliation can reach `cover_unverified`, but
never `creator_verified` with all covers or `public_verified` solely from
this snapshot. Independent remote image comparison and actual public playback
are follow-up work, as are the concrete account verifier, exclusive client
lease and a separately approved real-account test. Kuaishou stays a future
adapter, not a supported platform.

Tests: `python -X utf8 -m unittest -v test_matrixmedia_adapter`.

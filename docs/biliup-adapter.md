# Optional Bilibili short-video adapter (development)

This adapter calls a separately installed **biliup 1.3.8** through its CLI. It
does not modify the existing long-recording uploader, expose a new live-send
command, log in, or invoke a real upload in CI. The implementation is tested
with a simulated CLI and synthetic images; actual account-specific validation
and public playback evidence remain outstanding. See the
[upstream CLI documentation](https://doc.biliup.rs/guide/reference/cli.html)
and [pinned uploader source](https://github.com/biliup/biliup/blob/v1.3.8/crates/biliup-cli/src/uploader.rs).
Do not distribute client credentials or vendor binaries in this repository.

Prepare a private draft using an explicitly chosen category number and the
truthful HTTPS source URL (repost only). The category is part of the request
digest, not secretly added at send time.

```powershell
python -X utf8 publish_contract.py --catalog "D:/Catalog/catalog.sqlite3" --media-root "D:/ClipWork" --version "<version-id>" --platform bilibili --account "<account-hash>" --source "https://example.com/authorized-source" --bili-tid 21
```

The account hash uses the same non-secret SHA-256 identity scheme as the
existing long-recording account check. The client login file must already
exist locally; it is passed by path to biliup, not copied into the manifest,
database or repository. A human must authorize the specific request ID before
an integration calls the publication contract's send transport. No automated
production integration is enabled.

Preflight checks the pinned client, login-file identity, readable nonempty
creator inventory and independently observed owner of an existing work,
and refuses matching normalized titles or missing options. An empty creator
inventory requires manual review. The Bilibili category, source, title,
caption, tags, public visibility and exact video/cover hashes are preserved.
The uploader runs once after a durable reservation. An ambiguous response
with no unique successful BV is unknown, and is not retried or resolved by
matching a title alone. Any error after reservation requires reconciliation.

Reconciliation requires the known BV, verified account, exact creator
metadata, one video part and separately verified remote cover pixels. Only
HTTPS Bilibili image CDN URLs are accepted, without redirects, and image
data is bounded; a different/recompressed cover is conservatively unverified
even if visually similar. Creator verification is not anonymous playback
verification: the adapter never claims `public_verified`. If an actual
client/API version omits metadata or cover evidence, it stops rather than
relaxing checks. No live integration or platform claim is made until an
authorized end-to-end test with the installed client succeeds.

Offline tests: `python -X utf8 -m unittest -v test_biliup_adapter test_publish_contract`.

# Architecture / 架构

```mermaid
flowchart TD
    A[Rust-Srec session complete] --> B[Allowlist + read-only source validation]
    B --> C[Persistent local queue]
    C --> D[Merge and synchronize]
    D --> E[Optional audio-only preprocessing]
    E --> F[F1 overlay and valid danmu timeline]
    F --> G[Verify derivative]
    G --> H[Local ready]
    H -->|Only with explicitly enabled publish| I[Bilibili adapter]
    I --> J[Receipt reconciliation]
    C -. read-only .-> K[Studio preview]
    J -. read-only .-> K
    L[Optional clip workflow - future integrated module] -. local manifests .-> K
```

The Rust-Srec database is read-only. Source files are never replaced. Session identity, title, media hash and platform receipt are unique in the local ledger. A started publication with an uncertain receipt is reconciled before any new submission; a local lock cannot prevent another computer or manual upload from creating a duplicate.

A segment uses its recorded duration as its valid danmu interval. This avoids arbitrary grace thresholds, but does not infer missing media or prove that internal timestamp repairs are aligned; source duration discrepancy checks remain separate. Audio preprocessing is performed on synchronized media, using the configured FFmpeg via PATH. The derivative audio receipt records the source identity and duration. The original media is not edited.

The read-only preview serves only 127.0.0.1 and does not expose write/publish/open-file controls. Legacy clip JSON is projected as Bilibili-centric status; it is not the future unified content catalog.

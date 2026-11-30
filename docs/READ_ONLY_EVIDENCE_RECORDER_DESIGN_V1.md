# Read-only market evidence recorder: design v1 — NOT IMPLEMENTED OR ACTIVATED

Review2026-11-30. This is a future proposal, not collection authorization, an enabled
configuration or a fix for missing past receipts. No provider is instantiated here.
Recover existing archives first. New data cannot recreate November11–13 history.

## Reuse boundaries

Reuse `iat/mt5_connection.py`'s serialized owner (`_claim`, owner-thread identity,
quiet native calls, generation/lifecycle reporting and overdue-call handling),
`ReadOnlyMarketData`'s whitelisted candle reads, and B.2's explicit post-read UTC
capture semantics and fixed market-field filtering. Do not create a second owner,
parallel SDK calls, alternative account attachment, credential path or order adapter.
The current owner exposes M1/M5 rate reads; native Bid/Ask tick/range acquisition
would need a separately reviewed read-only extension through that same owner, not
monkey-patching private SDK methods. Dashboard/AI consumers only receive snapshots.

An overdue native SDK call is not cancellable by Python. Keep owner/exclusivity,
expose an explicit unavailable interval, and never issue competing reads/shutdowns.
Reconnection starts a new connection generation with gaps, not continuity approval.
Existing demo/read-only permission checks and fail-closed execution restrictions
remain prerequisites; this document does not authorize any terminal connection.

## Proposed event contracts and storage

| Event | Proposed immutable contents | Limits / assurance |
|---|---|---|
| Quote observation | Whitelisted native Bid/Ask, broker event epoch/time_msc, actual read-start/read-completion UTC and monotonic times, connection generation, local observation sequence, provider response ID/flags where actually available | Local sequence is **not** native broker tick sequence. Polling can miss changes; repeated unchanged ticks are new observations of one occurrence, not new native ticks |
| Range response | Actual query bounds/receipt, returned native occurrence order, boundary exclusions/overlap and rejected/ambiguous records | Query receipt is batch availability, not original individual receipt. Same-millisecond events/duplicates need a reviewed ordering contract; never invent it |
| Candle observation | Native frame/opening, exact OHLC/volume fields, actual batch receipt, explicit provider publication/close/finality/revision metadata if available; first-seen and changed-value observations kept separately | First seen is not publication; nominal close, position1 and elapsed time do not establish immutable finality. Preserve corrections as versions known at each observation |
| Connection/clock | Owner lifecycle/generation, missing/error ranges, read latency, UTC vs monotonic deltas, backward steps and clock-uncertainty evidence | Never shift event time or widen future/freshness tolerances to hide skew. Clock evidence must support comparison between event and acquisition clocks |
| Session/spec/cost | Immutable external-document references, issue/knowledge/effective ranges, source hashes and independent review bindings | Quote availability, close-only and new-position permission stay distinct. Weekly metadata alone is not dated holiday/maintenance proof; no automatic approval |

Prefer append-only normalized SQLite segments with immutable payload hashes and a
separate hash-chain event/checkpoint transaction, reusing B.2's atomic commit and
validation ideas after independent schema review. Store each native candle content
version once, plus compact observation references; write new candle batches only
on actual change. Do not repeatedly serialize the full research graph with identical
500-bar windows. Quote observations remain explicit; compression/dedup must preserve
actual acquisition/repetition information and all sequence/completeness limitations.
No lossy thinning, guessed missing bars or rewritten old revisions.

Bounded design budgets: one SDK operation in flight, bounded work queue and record
size, bounded per-frame cache, incremental compressed/archive segments and explicit
disk headroom/rotation limits. Backpressure or disk exhaustion must produce visible
unavailable/overflow boundaries; no silent dropped observations. Never let hashing,
AI inference or dashboard rendering compete with the serialized connection owner.
Independent native completeness requires provider/capture evidence; storage efficiency
or a clean hash chain cannot supply it.

## Restart, privacy and historical handoff

On restart, verify schema/code/configuration, source hashes and complete journal
prefix/checkpoint before appending. Record generation/restart and an explicit gap;
never fabricate events across downtime. Corrupt/truncated tails are retained for
offline review, not automatically repaired, truncated or resumed under another
engine version. An archive manifest binds exact original/normalized segment hashes,
code/configuration versions, authorized source, UTC scope and copy provenance.

Keep an unmodified consistent snapshot and all necessary sidecars. Online SQLite
backup/WAL consolidation, retention/deletion and operational stopping are separate
operator-approved procedures, not commands in the current audit. Current audit
supports only closed, sidecar-free rollback snapshots and rejects other layouts.

Retain market fields only. No account number, server label, terminal path, password,
token, arbitrary SDK error text or AI prompt/response in public evidence. Keep source
and full journals private with access controls, documented retention and explicit
usage/reviewer permission. Hashes provide integrity, not anonymity or feed authenticity.
Do not add network upload or automatic data deletion to this design.

Future E5 mapping must preserve native versus local sequence, occurrence versus
availability and version/correction time. It must retain original raw/normalized
hashes, native M1/M5 lineages, complete reviewed calendar, dated instrument/cost
applicability and independent evaluation/outcome/adapter approvals. If the acquisition
contract lacks fields E5 requires, report unsupported/unavailable; do not relabel a
polling or range archive as complete native receipt history. Qualify on genuine
inputs before any historical performance or capital-survival claim.

## Analysis-validity separation — documentary draft only

PR56's synthetic study remains unchanged: MONITORING at30.000s; structural age makes
exposure UNRESOLVED at30.001s despite a fresh quote, and the next M1 does not recover
that episode. In ideal zero-delay60s M1 cadence, `(30s,60s)` spans30 seconds, not a
measured historical failure probability. E5 still uses the original30000ms limit.

A separately versioned proposal should evaluate six distinct contracts:

1. Quote freshness: occurrence age and actual availability, exact side prices,
   sequencing and original clock uncertainty. A new receipt cannot refresh old ticks.
2. Structural validity: last eligible closed M1/M5 evidence, confirmed dependencies,
   invalidations/revisions and independent knowledge time. Do not re-date identical
   closed structure on each quote.
3. Expected cadence: verified close/publication schedules and explicit late/missing
   deadlines, including session breaks and partial-bar uncertainty; no fixed-second
   substitute for unverified broker calendar semantics.
4. Data continuity: missing/rejected observations, connection generations and capture
   coverage, separately from a legitimate verified no-quote closure.
5. Protective monitoring: explicitly review whether a native price-based stop or
   liquidation remains observable while structural decisions are stale. Preserve
   side/receipt/competing-event and unavailable-data uncertainty; a software age gate
   must not be assumed to model broker stop behavior.
6. Entry eligibility: all current structural/data/session/risk/source gates still
   required. Quote-only visibility never authorizes entry or an updated hypothesis.

Before implementation: specify truth tables, causal availability and deadline
rules, simultaneous stale-structure/native-stop event ordering, snapshot/knowledge
identities and transition/recovery policy. Test missing/late M1/M5, frozen/duplicate
quotes, skew/backward UTC, reconnects, unverified breaks, conflicting corrections,
stop-out gaps and ties. Require independent full/full/prefix and future-append
invariance plus unchanged v1 baseline comparisons; publish unresolved denominators.
Any changed protection behavior, deadline or threshold needs a new frozen protocol
and independent review in a separate PR. No runtime switch, default change, private
journal rewrite or activation is included here. READ_ONLY_SHADOW, WAIT and execution
disabled remain invariant; no new collector or live paper service is started.

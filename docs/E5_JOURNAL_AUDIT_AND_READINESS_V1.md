# E5 evidence recovery, offline journal audit and data readiness v1

Parent: draft PR56 exact `5855656be0ff9e88cca4b89adb6f45fb3859b2ad`.
Review date:2026-11-30. **No private Windows journal or export was supplied to cloud.**
Historical performance UNMEASURED; validation PENDING; comparisons NOT_RUN;
DATA_NOT_QUALIFIED; Exness BLOCKED. No historical benchmark ran.

## Updated evidence inventory

The [operator-context record](source_reviews/e5-journal-operator-context-v1.json)
separates newly supplied statements from actual cloud observations. It records
**operator-reported** LOCAL_MECHANICAL_MATCH at original scope
`2026-11-11T00:00:00+00:00` through **`2026-11-13T22:00:00+00:00`**, not November14.
Original files/report are locally available, but no actual file hashes or reproduction
from this new local run are asserted here. That mechanical result does not approve
source lineage, calendars, finality, native quote capture, costs or replay.

| Input | Known here | Unresolved until local audit |
|---|---|---|
| Existing native Exness CSVs and original boundary report in E:\IAT2\Data | Operator reports exact-window mechanical match; historical source evidence remains unqualified | Actual current hashes, source documents, finality and all E5 reviews |
| b2_clock_validation_20261123/shadow.sqlite3 | Operator-supplied private location; schema not yet inspected in this investigation | Closed consistent snapshot, actual schema/engine/source/checkpoint/event/projection integrity, dates, capture fields and snapshot provenance |
| iat3-live-20261124-124920/research.jsonl | Approx1.73GB operator-reported, not measured here; one Bid-only sample | Whole-file Ask/sequence/availability coverage, supported versions, complete hash chain, clocks, lineage, breaks and defects |
| Same directory/raw-candles.jsonl | One M1 raw-batch sample with OHLC/time/volume/spread | M1/M5 coverage, repeated/changed candles, explicit per-bar publication/finality; position1 does not prove permanent finality |
| Same directory/ai-commentary-v3.jsonl | Private analytical journal, not market quote evidence | Version, record chain and recorded timestamps; commentary never substitutes for native observations |
| Public2021 pilot and catalogs | PR56 recovered hashes but rejected source qualification | Existing blockers unchanged: derived M5, missing upstream/receipts/calendar/finality/reviews; not an Exness2026 substitute |

The sampled `observed_at_utc` is the producer's MT5 event time. `acquired_at_utc`
is a separate batch-completion observation. A sampled missing Ask/sequence is not
an assertion about every record. Never derive Ask from candle spread or import
missing receipts from another journal/date. November23/24 observations cannot
retroactively supply November11–13 receipts, finality or specifications.

## Corrected boundary verifier

`Verify-IATBoundaryEvidence.ps1` now resolves script-relative defaults **after** its
parameter block using PSCommandPath, and supports `-StartUtc`/`-EndUtc` on PowerShell5.1.
Python verifies the original report's checksum, safety and valid scope first. With
both bounds omitted, it derives them from that report. Both explicit bounds must
match its normalized UTC scope; otherwise ORIGINAL_WINDOW_MISMATCH blocks before
recomputation. One bound gives WINDOW_BOUNDS_MUST_BE_PAIRED; invalid original scope
gives ORIGINAL_WINDOW_INVALID. No date extension, trimming or data rewrite is offered.
Existing before/after hashes and all assurance conflicts remain intact.
Locale-formatted date arguments are rejected with AUDIT_UTC_WINDOW_INVALID_OR_AMBIGUOUS;
there is no culture-based fallback. The Windows CI harness explicitly serializes
DateTime/DateTimeOffset objects read from JSON back to UTC ISO strings before passing
them across PowerShell7/5.1. This fixes argument coercion, not evidence timestamps.

## Audit contracts and resource bounds

`diagnostics/audit_e5_journals.py` is standalone offline research. It neither imports
the optional MetaTrader5 SDK nor initializes a provider, activates AI, runs E5,
approves data or starts/stops a service. It uses these **actual writer contracts**:

| Source | Scoped integrity checks |
|---|---|
| research.jsonl, log_version1 | ShadowLog record digest excluding sha256, previous_entry_sha256 from null genesis, raw source references, report snapshot_id excluding itself |
| raw-candles.jsonl, log_version1 | source_id equals digest(raw); exact envelope; no fictional hash chain added |
| commentary versions2/3 | CommentaryJournal/AIJournal digest excluding sha256 and previous_entry_sha256 from null genesis; fixed WAIT/execution safety |
| B.2 SQLite schema1 / engine live-shadow-1.0.2 | Metadata digest; source content hashes; contiguous event seq, packet ID, previous event/meta hash, event digest; checkpoint vs last state hash (or actual initial-state hash); latest artifact projections vs effects |

Other versions, schemas, extra tables/views/triggers, unsafe record envelopes or
missing chain prefixes remain unsupported, not auto-migrated. SQLite inspection
**does not replay the state reducer** or authenticate provider data. Recomputed
checksums alone can never establish completeness, authenticity or truth. Hash
integrity and data-quality diagnostics are separate properties. Unknown/unparsed
records are counted and excluded from claims about inspected field coverage.

JSONL is streamed with bounded readline, default8MiB per record (explicit maximum16MiB).
Oversized lines are drained in bounded chunks and flagged, never loaded whole.
Malformed JSON, duplicate keys, nonfinite values and unterminated tails remain
visible. There is no sorting, repair, interpolation or synthetic fallback. Bounds
also include32GiB/source,10million physical records/source,2million hashed index
entries and256MiB disposable index disk. Cache is fixed1MiB. Spool limits stop the
inspection explicitly; never truncate quietly and call the remainder validated.
The temporary index contains hashes/counters only, is outside Git and is removed.

Input SHA256 is computed over exact bytes and checked again after inspection with
file identity/size/mtime checks. For JSONL this means one streaming inspection plus
one streaming rehash; SQLite has before/after hashes. On source mutation or a
resource failure, unchanged/integrity/completion claims are withheld. No evidence
normalization, repair or original-file rewrite occurs. The bounded-memory regression
uses >10MiB invented data, **not** an invented1.73GB operator archive or actual full
local-file validation. Real runtime, record sizes and findings remain unmeasured.

### Observations and uncertainty

Per-source statistics include valid/malformed/unterminated/oversized/recognized
records; versions; acquisition, quote and commentary UTC coverage; actual Bid/Ask
field counts; explicit sequence/availability declarations; acquisition-minus-event
age; repeated quote occurrences versus repeated observations; backward clocks;
nominal observation gaps; recorded disconnections/generation changes where supported;
M1/M5 raw and normalized batch coverage; nominal intrabatch gaps/grid slots,
duplicate/out-of-order openings and observed
OHLC changes, plus explicit revision/close/availability/finality fields.

Quote field denominators are **inspected representations**: a B.2 current quote and
the same tick in a range batch are distinct stored representations, not two native
events. Separate observation/range counters preserve that distinction. Packet
receipt does not establish every range tick's individual receipt. Repeated polling
is not complete tick capture. Nominal gaps use a reported30s diagnostic threshold,
not a changed broker freshness threshold or proof of missing in-session market data.
Changed OHLC is an observed revision candidate, not independently established broker
correction/finality. Per-bar finality is never inferred from acquisition or position1.

An explicit target window audits **all bytes** and reports out-of-window timestamps;
it does not silently filter to match the target. This is important for the older
historical window versus newer private journals. Missing feeds/bases/native sequences,
publication/correction policies and independent review remain blockers even if every
scoped checksum passes. Unknown private fields and prose are neither printed nor
copied into reports. Source aliases, UTC ranges, hashes, fixed reason codes and
aggregate counts are retained; no account/server/token names, raw prices, raw records
or commentary prose are published. Keep even these redacted reports private.

### SQLite snapshot requirement

The operator must supply a genuinely authorized **closed, consistent offline copy**,
with all sidecars and capture/copy provenance preserved separately. The explicit
AuthorizedOfflineSnapshot flag is an operator attestation, **not independent review**.
The audit never copies an active database, stops a collector, checkpoints, vacuums,
repairs or deletes a sidecar. Any -wal/-shm/-journal presence, WAL-mode header,
active exclusive lock, unsupported schema or changed bytes blocks SQLite inspection.
WAL/sidecar snapshots need separately reviewed support, not deletion of the sidecars.

Source URI is mode=ro with query_only, bounded row size/cache and a read transaction.
Only the audit's own disposable hash index is writable. An unchanged, sidecar-free
file cannot prove that no idle writer exists; the operator's offline-copy attestation
and original collector/copy provenance are still necessary. Copy time/original
source hash stay null when unavailable; the metadata version label does not
authenticate the original collector code. Do not point this flag at a running journal.

## One consolidated next operator command

Only after confirming the default paths refer to authorized closed snapshots (or
supplying private snapshot path overrides), run from the reviewed checkout root:

```powershell
powershell.exe -NoProfile -File .\diagnostics\Audit-IATE5Evidence.ps1 -AuthorizedOfflineSnapshot
```

Windows10 / PowerShell5.1 / existing Python3.11. Defaults use the exact four supplied
journal paths under E:\IAT2-Private-Journals, the existing E:\IAT2\Data boundary inputs,
and the operator-reported original11th00:00–13th22:00 UTC target. A new GUID output
directory is created under E:\IAT2\Data; originals are untouched. No installs,
network, credentials, terminal, new capture or downloaded scripts are required.
If no authorized closed SQLite snapshot exists, **do not attest one**: arrange an
authorized consistent copy outside this procedure, retaining source hashes/copy
method/sidecars/code-version provenance, then supply -ShadowSqlite with that path.
Do not stop/restart services or delete SQLite sidecars to force inspection.

Optional path overrides: ResearchJournal, RawCandles, Commentary, ShadowSqlite,
M1Csv, M5Csv, OriginalReport, CalendarPath, OutputDirectory, PythonExe. StartUtc/EndUtc
must be paired and match the original report for boundary reproduction. SkipBoundary
runs journal inspection alone. MaxRecordBytes is an explicit bounded resource option,
never a market freshness/quality tolerance change. New output paths are mandatory.

Outputs are `journal-audit.json/.txt`, `evidence-readiness.json/.txt`, and the unchanged
boundary diagnostic plus `boundary/evidence-summary.json` when requested. A reserved
FAIL/RUN_INCOMPLETE report is used for atomic publication; interrupted work cannot
leave a completed success claim. The consolidated report binds journal and boundary
payload hashes. It always says BLOCKED/E5 admission NOT_RUN. Exit3 means completed
research, even if findings include integrity/data problems; exit2 means an incomplete,
unsafe or unavailable operation. Inspect counts, all_records_recognized, complete_scan,
unchanged and reason codes together; byte scanning alone is not full record coverage.

The operator need not inspect dozens of fields. Read evidence-readiness.txt first,
then supply authorized redacted reports privately for review. Keep raw archives,
full journals, correspondence and account information off GitHub. A hash or this
summary cannot replace authorized reviewer access to actual supporting evidence.

## E5 readiness and remaining blockers

1. Recover actual native same-feed M1/M5 and Bid/Ask occurrence/availability/sequence
   records for the **same preregistered warm-up/evaluation/outcome interval**. If no
   original receipts or independently reviewed availability contract exists, retain
   NATIVE_RECEIPT_HISTORY_OR_REVIEWED_AVAILABILITY_CONTRACT_UNAVAILABLE.
2. Independently resolve dated Exness21:58 closure,23:00 vs23:00:30 quotation return,
  23:02 new-position permission, Friday/weekend, holidays/regular maintenance and
   partial21:55 M5 finality. Local arithmetic match does not approve any of these.
3. Obtain source rights/entity/feed/Bid mapping, actual publication/finality/corrections,
   dated specifications, spread/commission/slippage/financing, margin/liquidation and
   independent evaluation/outcome/adapter reviews. No zero-cost or guessed defaults.
4. Run PR55's **actual unchanged admission/replay** only after all evidence qualifies.
   This audit has no admission bypass and never runs the benchmark. Fixed USD50,
   SR_REJECTION_M1_CONFIRMATION, risk/exit/protection, policies and prefix contracts
   remain unchanged. Frozen protocol SHA256:
   `e31b4c038dccdee4426cbdef879ef0ea23f2a8afd57b8d4309042194da4c01c8`.

The [recorder design and analysis-validity proposal](READ_ONLY_EVIDENCE_RECORDER_DESIGN_V1.md)
are design-only. No new recorder, model, threshold, permission or service is activated.
A [labeled synthetic example](research_audits/e5-journal-readiness.synthetic.json)
shows the output format only; none of its results describe operator data.
Tests and actual CI results are reported in the PR; existing golden outputs are not
changed to accommodate this work. Strategy equivalence is checked by unchanged
production source/protocol and the inherited full suite, not a profitability claim.

# Personal Exness DEMO experiment v1

This branch prepares a real MT5 DEMO order adapter; development and CI use invented
SDKs only. It does not establish historical qualification, profitability, or real
terminal success. Production and historical consumers remain READ_ONLY_SHADOW,
WAIT and execution_allowed=false. No existing strategy or assurance gate changes.

## Implementation and limits

The isolated `iat.experimental_demo` package is imported only by its new launcher.
There are no imports into Flask research APIs, live read-only acquisition, E5,
Stage-A rehearsal or protected paper accounting. All SDK operations belong to one
owner thread. HTTP requests only queue commands or read detached snapshots.
No AI/LLM, login, account selection, permission modification or auto-installation.

A dedicated, already logged-in Exness USD **hedging DEMO** terminal is required.
The operator locally pins SHA256(login,server,company); no account number, server
or password is written to source, public evidence or console output. Every SDK
operation checks DEMO type, identity and connectivity before and after. Trading
operations additionally check explicit arming and existing terminal permissions.
Real, contest, unknown and netting accounts are refused. The adapter never
changes terminal settings. Do not use the read-only dashboard against this same
terminal while trading permissions are enabled: that dashboard intentionally
requires them disabled.

**MT5 has no atomic account-bound order_send.** External account switching can
race between the final check and submission. Software pre/post checks cannot
eliminate this risk. The activation acknowledgement requires a dedicated terminal
and no manual/account switching activity. Do not interpret binding as atomic.
This remains an experimental limitation, not a solved broker guarantee.

A durable SQLite intent is committed before every entry; a process-exclusive
lease, config binding, hash-chained learning events and checked SQL projection
prevent duplicate admissions across restart. The same setup identity cannot be
re-entered even after close. A timeout, partial fill, missing history, ambiguous
response or uncertain close blocks new entries. The adapter does not resend or
infer failure from absent history. An uncertain close is never automatically
retried. Broker comments can be truncated/rewritten; this leaves reconciliation
blocked rather than adopting a position. Only ledger-owned position identifiers
and matching magic/symbol are closed. Unrelated/manual positions are never closed.
Any XAUUSD position/order blocks a new entry. Never resolve uncertainty by deleting
or replacing the state directory. Broker rejection without sufficient history
can conservatively remain unresolved; manual terminal/history review is required.

Known-ticket protection/volume discrepancies latch new entries and remain visible.
An explicit emergency/close can reduce that exact known position, with fresh
quotes and identity checks. Missing identity or an uncertain prior close blocks
that attempt. Disconnection can prevent all closes: broker-side SL is essential.
The application never claims emergency liquidation is guaranteed.

## Frozen analytical behavior and present session blocker

`LiveStrategy` reuses the **same** upstream shared `_evaluate_rules` S/R rejection predicate
function, `_targets` ordering and opposing-CHoCH detector. M1 must provide the
immediately following closed confirmation; M5 must remain compatible under the
original rules. No indicators, voting, score/threshold changes or 50-second exit.
The nearest existing opposing-zone contact is TP; the existing frozen zone-loss
boundary including break tolerance is SL. Prices are never fabricated or rounded
into a different structural decision: a boundary off the broker tick grid is
rejected. Structural zone loss, opposing M1 CHoCH and original WICK_CONTACT target observations use eligible closed M1 candles strictly after qualification;
server SL/TP remains independent. The existing 30-second analysis-age bound is
retained; stale analysis does not become a timer exit.

The internal LIVE projection is **not** an E1/SR synthetic or historical report
and does not register an E5 source. VALIDATED_LIVE context always receives the
existing session validator. Native arrays from position=1 are checked whole:
forming/future bars, gaps, revisions, missing warm-up, unavailable calendar or
blocked calendar stop entry analysis. Polling position=1 is not independent
historical finality or capture-completeness evidence.

**The existing Exness candidate calendar remains BLOCKED.** This PR does not
supply or approve its missing independent session/finality evidence. START arms
only the separate adapter; it cannot override that analytical blocker. Without
eligible session assurance the integrated dashboard shows WAIT and sends no
entries. The next operator action is local DEMO validation, not a claim that this
branch will already trade through the unresolved calendar. No fake calendar,
source label, synthetic fixture or edit to verification flags is a workaround.

## USD50 and costs

The starting experimental allocation is USD50 even if the broker DEMO balance is
larger. Budget per entry is 1% of the least of USD50, remaining USD50 allocation
plus IAT realized net P&L, actual balance and actual equity. Broker
order_calc_profit at SL includes configured worst entry deviation and the
explicit operator-declared round-trip cost reserve per lot. Volume is floored to
broker step; minimum lot exceeding budget is rejected. Margin comes from
order_calc_margin plus order_check and cannot exceed either actual free margin
or the remaining USD50 allocation used by the risk calculation; absent/invalid calculations fail closed.
There is no deposit/reset, martingale, grid, averaging or top-up of partial fills.

The reserve is an **explicit experiment assumption**, not verified historical
cost data. Supply a conservative locally reviewed value; zero must be a deliberate
operator declaration and is never a default. Gaps/slippage can exceed a planned
1% loss despite SL; broker execution/stop-out conditions are not guaranteed.
Demo results are actual DEMO account results, never live-money or historical
performance evidence.

Dashboard balance/equity are account-wide and labeled separately from IAT-only
floating and closed net P&L. Closed metrics use actual position-linked broker deals
including commission, swap and fee. Win rate is a measured completed-trade ratio,
not confidence. Profit factor is null until a loss denominator exists. Maximum
drawdown is explicitly sampled IAT-equity drawdown; unobserved intratick peaks and
troughs cannot be reconstructed. An empty or truncated broker history is not proof
of a zero result. Server time, broker comments/history and local clock remain
local-terminal validation requirements.

## Windows 10, PowerShell 5.1, Python 3.11

Use the reviewed checkout and already installed `requirements.txt` and MetaTrader5
package. The launcher never downloads/installs dependencies. No credentials in
config. Stop here if you do not have a dedicated authorized DEMO terminal.

First run **read-only local terminal inspection**, providing the actual dedicated
terminal executable path (no SDK calls run in cloud/CI):

```powershell
powershell.exe -NoProfile -File .\diagnostics\Start-IATExperimentalDemo.ps1 -ValidateOnly -InspectDemo -TerminalPath 'C:\YourDedicatedDemoTerminal\terminal64.exe'
```

This does not order, login, enable permissions, start a collector or write a ledger.
It reports a **local** demo fingerprint. Existing Stage-A inspection fields still
state its own adapter/strategy readiness is unavailable; they are not promotion
of research qualification. Do not publish the fingerprint or full terminal logs.

Create a private config outside Git using the returned fingerprint and explicitly
reviewed spread/deviation/cost ceilings; for example (replace every placeholder):

```json
{
  "version": 1,
  "expected_account_fingerprint": "REPLACE_WITH_LOCAL_64_CHARACTER_FINGERPRINT",
  "max_spread_points": "REPLACE_WITH_REVIEWED_POSITIVE_CEILING",
  "max_deviation_points": 2,
  "round_trip_cost_reserve_per_lot": "REPLACE_WITH_REVIEWED_USD_PER_LOT_RESERVE",
  "magic": 730058,
  "starting_capital": "50",
  "risk_fraction": "0.01"
}
```

Offline validation uses the **same launcher**, never imports/initializes MT5 and
creates no ledger:

```powershell
powershell.exe -NoProfile -File .\diagnostics\Start-IATExperimentalDemo.ps1 -ValidateOnly -Config "$env:LOCALAPPDATA\IAT\demo-experiment.json"
```

Explicit local activation (still starts **PAUSED**, requires START DEMO in the UI):

```powershell
powershell.exe -NoProfile -File .\diagnostics\Start-IATExperimentalDemo.ps1 -ActivateDemo -AcknowledgeDedicatedTerminal -AcknowledgeUnqualifiedExperiment -Config "$env:LOCALAPPDATA\IAT\demo-experiment.json" -StateDirectory "$env:LOCALAPPDATA\IAT\demo-experiment-state" -TerminalPath 'C:\YourDedicatedDemoTerminal\terminal64.exe' -SessionConfig '.\config\profiles\exness-xauusd-v2.candidate.json'
```

The supplied candidate remains BLOCKED; this command is not calendar approval.
Default is ValidateOnly. ValidateOnly+ActivateDemo is rejected. Review terminal
permissions locally; the script neither enables nor disables them. Do not enable
real-account execution, change the active account, or use another application on
the dedicated terminal. Loopback dashboard: http://127.0.0.1:8770. Controls require
same-origin POST plus a per-process token and browser confirmation. They return
queued, not executed, acknowledgements; verify the resulting snapshot.

- START DEMO permits entry attempts only after all account/market/strategy gates.
- PAUSE NEW ENTRIES retains reconciliation, structural exits and server stops.
- CLOSE IAT POSITION pauses entries and attempts only the owned position close.
- EMERGENCY STOP durably latches new entries and attempts that same close. The
  latch has no automatic reset; a restart does not clear it.
- Ctrl+C stops monitoring, **does not promise to close a position**. Inspect the
  dedicated terminal. The server-side stop is independent of this Python process.

Keep the ledger/config private. Never reset/delete state to get around ambiguous
orders, account mismatch, losses or the emergency latch. Recover via broker deal
history and independent code/ledger review; there is intentionally no forced
"assume rejected" button.

## Validation and delivery evidence

Tests use only invented account IDs, prices, fills and SDK responses. No real SDK
import/initialize/order calls occur in tests. Focused and full CI counts and head
are recorded in the draft PR. Windows CI invokes the actual PowerShell5.1 launcher
from an unrelated working directory in ValidateOnly mode, with no MetaTrader5
package, and checks activation rejection. Real local validation, calendar
assurance and any actual DEMO fill remain **NOT_RUN** in cloud.

Baseline comparison on the exact parent 224acdb was performed before extraction.
Original and refactored complete S/R outputs were equal in both invented
directions. New regressions freeze those original report SHA256 values:

- bullish: `472bf20e7fae47d3ea5ea6f796f395dbe1d047835d4a8d94eef93830aa6f941a`
- bearish: `7d082ba153b27aab1e7096753974d6016734eb890b3b80b2ab319d96498a8bb5`

The extraction moves predicates without changing public report validation.

The launcher resolves the existing Python3.11 executable before invoking the CLI;
`-PythonExe` optionally pins an existing Python3.11 environment. CI passes the
setup-python executable explicitly and treats expected blocked exit2 as a tested
assertion, then exits its smoke step successfully. No package is installed by the launcher.

Later closed-M1 target contact preserves the E2 WICK_CONTACT rule (including
Bid-chart references for shorts). A resulting close uses the then-fresh native
side quote, never the historical candle price. The original confirmation candle
cannot trigger a pre-entry exit. Concurrent structural observations are recorded
together without claiming intrabar event order. Broker-side TP is additionally
explicit as an experimental order protection, not an inferred OHLC fill.

Accounting completeness requires the original matching entry deal and full exit
volume for every closed position, not merely nonempty history. Truncated history
yields unresolved metrics. Recorded charges on open positions enter experimental
equity immediately; unallocated broker charges are outside the position-linked
metric scope and must not be presented as complete account attribution. Account-wide
balance and equity remain separately reported directly from MT5.

Native side price, quote freshness and entry-analysis age are checked again after
all durable intent writes, immediately before order_send. There is no intervening
ledger write. A delayed/changed quote or aged analysis prevents sending and leaves
a conservative unresolved reservation; the system does not automatically retry it.
The same last-moment quote check applies to closes. Transport latency and external
terminal switching still cannot be made atomic with the broker by Python.

Dashboard `entry_signal` is the original strategy candidate direction, while
`signal`/`execution_allowed` describe this snapshot's verified submission decision.
Risk rejection, paused entries, existing positions and unresolved submissions show
WAIT/false even if the strategy candidate is BUY or SELL. `execution_armed` and
`new_entries_enabled` separately display operator controls; neither bypasses gates.

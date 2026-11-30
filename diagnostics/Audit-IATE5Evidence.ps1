# Windows PowerShell 5.1, existing Python 3.11, offline read-only audit only.
[CmdletBinding()]
param(
    [switch]$AuthorizedOfflineSnapshot,
    [string]$ResearchJournal='E:\IAT2-Private-Journals\iat3-live-20261124-124920\research.jsonl',
    [string]$RawCandles='E:\IAT2-Private-Journals\iat3-live-20261124-124920\raw-candles.jsonl',
    [string]$Commentary='E:\IAT2-Private-Journals\iat3-live-20261124-124920\ai-commentary-v3.jsonl',
    [string]$ShadowSqlite='E:\IAT2-Private-Journals\b2_clock_validation_20261123\shadow.sqlite3',
    [string]$M1Csv='E:\IAT2\Data\XAUUSD_M1_Exness_20261111_20261113.csv',
    [string]$M5Csv='E:\IAT2\Data\XAUUSD_M5_Exness_20261111_20261113.csv',
    [string]$OriginalReport='E:\IAT2\Data\b2_historical_boundaries_20261123.json',
    [string]$CalendarPath,
    [string]$StartUtc='2026-11-11T00:00:00+00:00',
    [string]$EndUtc='2026-11-13T22:00:00+00:00',
    [string]$OutputDirectory,
    [string]$PythonExe,
    [int]$MaxRecordBytes=8388608,
    [switch]$SkipBoundary
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
try {
    if (-not $AuthorizedOfflineSnapshot) {
        Write-Output 'BLOCKED: AUTHORIZED_CONSISTENT_OFFLINE_SNAPSHOT_REQUIRED. Use closed consistent authorized copies with all snapshot provenance. Do not stop a collector or copy an active database through this audit.'
        exit 2
    }
    $scriptDirectory=Split-Path -Parent $PSCommandPath
    if (-not $CalendarPath) { $CalendarPath=Join-Path $scriptDirectory '..\config\profiles\exness-xauusd-v2.candidate.json' }
    if (-not $OutputDirectory) { $OutputDirectory=Join-Path 'E:\IAT2\Data' ('e5-journal-audit-'+[Guid]::NewGuid().ToString('N')) }
    if (-not $PythonExe) {
        $PythonExe=(& py -3.11 -c 'import sys; print(sys.executable)' 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or -not $PythonExe) { throw 'Existing Python required' }
    }
    $version=(& $PythonExe -c 'import sys; print(sys.version_info[0],sys.version_info[1])' 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $version -ne '3 11') { throw 'Existing Python 3.11 required' }
    $arguments=@((Join-Path $scriptDirectory 'audit_e5_journals.py'),
        '--research',$ResearchJournal,'--raw-candles',$RawCandles,'--commentary',$Commentary,
        '--shadow-sqlite',$ShadowSqlite,'--authorized-offline-snapshot','--output-directory',$OutputDirectory,'--max-record-bytes',$MaxRecordBytes)
    if ($StartUtc) { $arguments+=@('--start-utc',$StartUtc) }
    if ($EndUtc) { $arguments+=@('--end-utc',$EndUtc) }
    if (-not $SkipBoundary) { $arguments+=@('--boundary-m1',$M1Csv,'--boundary-m5',$M5Csv,'--boundary-original-report',$OriginalReport,'--boundary-calendar',$CalendarPath) }
    & $PythonExe @arguments
    $code=$LASTEXITCODE
    if ($code -notin @(2,3)) { throw 'Audit did not complete safely' }
    $report=Join-Path $OutputDirectory 'journal-audit.json'
    if (-not (Test-Path -LiteralPath $report -PathType Leaf)) { throw 'No completed audit report' }
    $r=Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
    if ($r.status -ne 'BLOCKED' -or $r.execution_allowed -ne $false -or $r.signal -ne 'WAIT' -or
        $r.mode -ne 'READ_ONLY_SHADOW' -or $r.exness -ne 'BLOCKED' -or $r.qualification -ne 'DATA_NOT_QUALIFIED' -or
        $r.historical_validation -ne 'PENDING' -or $r.historical_comparisons -ne 'NOT_RUN' -or
        $r.historical_performance -ne 'UNMEASURED' -or $r.e5_admission -ne 'NOT_RUN') { throw 'Audit safety invariant failed' }
    Write-Output ('Private audit directory: '+$OutputDirectory)
    Write-Output 'Exit 3 is completed offline research, not E5 admission. Exit 2 is incomplete/blocked. No collectors or broker connections were started.'
    exit $code
} catch {
    Write-Output 'BLOCKED: use existing Python 3.11, authorized closed local files and a NEW private output directory. No source modification, repair, checkpoint or installation was attempted.'
    exit 2
}

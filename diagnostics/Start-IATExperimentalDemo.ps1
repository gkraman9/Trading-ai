# Windows PowerShell 5.1 / Python 3.11. No installs or permission changes.
[CmdletBinding()]
param(
 [switch]$ValidateOnly,
 [switch]$InspectDemo,
 [switch]$ActivateDemo,
 [switch]$AcknowledgeDedicatedTerminal,
 [switch]$AcknowledgeUnqualifiedExperiment,
 [string]$Config,
 [string]$StateDirectory,
 [string]$SessionConfig,
 [string]$TerminalPath,
 [string]$PythonExe,
 [int]$Port=8770
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
try {
 if ($ValidateOnly -and $ActivateDemo) { throw 'ValidateOnly cannot activate' }
 if (-not $ActivateDemo) { $ValidateOnly=$true }
 $scriptDirectory=Split-Path -Parent $PSCommandPath
 if (-not $PythonExe) {
  $PythonExe=(& py -3.11 -c 'import sys; print(sys.executable)' 2>$null | Out-String).Trim()
  if ($LASTEXITCODE -ne 0 -or -not $PythonExe) { throw 'Existing Python required' }
 }
 $version=(& $PythonExe -c 'import sys; print(sys.version_info[0],sys.version_info[1])' 2>$null | Out-String).Trim()
 if ($LASTEXITCODE -ne 0 -or $version -ne '3 11') { throw 'Python 3.11 required' }
 $argsList=@((Join-Path $scriptDirectory 'run_experimental_demo.py'),'--port',$Port)
 if ($ValidateOnly) { $argsList+='--validate-only' }
 if ($InspectDemo) { $argsList+='--inspect-demo' }
 if ($ActivateDemo) { $argsList+='--activate-demo' }
 if ($AcknowledgeDedicatedTerminal) { $argsList+='--acknowledge-dedicated-terminal' }
 if ($AcknowledgeUnqualifiedExperiment) { $argsList+='--acknowledge-unqualified-experiment' }
 if ($Config) { $argsList+=@('--config',$Config) }
 if ($StateDirectory) { $argsList+=@('--state-directory',$StateDirectory) }
 if ($SessionConfig) { $argsList+=@('--session-config',$SessionConfig) }
 if ($TerminalPath) { $argsList+=@('--terminal-path',$TerminalPath) }
 & $PythonExe @argsList
 exit $LASTEXITCODE
} catch {
 Write-Output 'BLOCKED: use existing Python 3.11 and private local configuration; no permission changes or installs were attempted.'
 exit 2
}

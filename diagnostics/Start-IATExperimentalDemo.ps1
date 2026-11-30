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
 [int]$Port=8770
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
try {
 if ($ValidateOnly -and $ActivateDemo) { throw 'ValidateOnly cannot activate' }
 if (-not $ActivateDemo) { $ValidateOnly=$true }
 $scriptDirectory=Split-Path -Parent $PSCommandPath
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
 & py -3.11 @argsList
 exit $LASTEXITCODE
} catch {
 Write-Output 'BLOCKED: use existing Python 3.11 and private local configuration; no permission changes or installs were attempted.'
 exit 2
}

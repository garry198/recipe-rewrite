[CmdletBinding()]
param(
    [string]$IdsFile,
    [switch]$IncludeDraft,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$options = @()
if ($PSBoundParameters.ContainsKey('IdsFile')) {
    $options += @('--ids-file', (Resolve-Path -LiteralPath $IdsFile).Path)
}
if ($IncludeDraft) { $options += '--include-draft' }
if ($Apply) { $options += '--apply' }
& 'C:\kdp\shared\.venv\Scripts\python.exe' (Join-Path $PSScriptRoot 'clean_titles.py') @options
exit $LASTEXITCODE

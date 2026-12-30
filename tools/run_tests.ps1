param(
    [string]$Python = (Join-Path $PSScriptRoot '..\..\..\shared\.venv\Scripts\python.exe')
)

$ErrorActionPreference = 'Stop'
$utf8 = [Text.UTF8Encoding]::new($false)
$oldEncoding = [Console]::OutputEncoding
$oldIO = $env:PYTHONIOENCODING
$passed = $failed = $status = 0

function Measure-Suite([string]$Log, [int]$Code) {
    # unittest includes a final OK or individual FAIL headers. Count only once.
    if ($Log -cmatch '(?m)^Ran (\d+) tests?\b') {
        $total = [int]$Matches[1]
        $bad = 0
        if ($Log -cmatch '(?m)^FAILED \(([^)]+)\)') {
            foreach ($item in [regex]::Matches($Matches[1], '(?:failures|errors|unexpected successes)=(\d+)')) {
                $bad += [int]$item.Groups[1].Value
            }
        }
        if ($Code -ne 0) { $bad = [Math]::Max(1, $bad) }
        $good = [Math]::Max(0, $total - $bad)
    } else {
        $good = [regex]::Matches($Log, '(?m)^OK\b').Count
        $bad = [regex]::Matches($Log, '(?m)^FAIL\b').Count
        if ($Code -ne 0) { $bad = [Math]::Max(1, $bad) }
        elseif ($good + $bad -eq 0) { $good = 1 }
    }
    return $good, $bad
}

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    [Console]::OutputEncoding = $utf8
    $env:PYTHONIOENCODING = 'utf-8'
    $suites = & "$PSScriptRoot\test_suites.ps1"
    if (!$suites) { throw 'Empty test suite list' }
    foreach ($suite in $suites) {
        try {
            # Windows PowerShell wraps native stderr in ErrorRecord objects.
            $ErrorActionPreference = 'Continue'
            $lines = & $Python $suite 2>&1
            $code = $LASTEXITCODE
            $log = $lines -join "`n"
        } catch {
            $code = 1
            $log = $_.Exception.Message
        } finally {
            $ErrorActionPreference = 'Stop'
        }
        $good, $bad = Measure-Suite $log $code
        $passed += $good
        $failed += $bad
        "$suite exit=$code ok=$good fail=$bad"
        if ($code -ne 0) {
            $status = 1
            $log -replace '(\d+)\s+(passed|failed)', '$1 [$2]'
        }
    }
    if ($failed) { "$failed failed, $passed passed" }
    else { "$passed passed" }
} finally {
    Pop-Location
    $env:PYTHONIOENCODING = $oldIO
    [Console]::OutputEncoding = $oldEncoding
}
exit $status

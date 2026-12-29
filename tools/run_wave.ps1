# Запуск волны adapt или translate одной командой (dry-run по умолчанию).
# В режиме adapt:     -Ids / -IdsFile = recipes3.id (исключения из wave_exclude.txt + -Exclude).
# В режиме translate: -Ids / -IdsFile = recipe_rewrite.id исходных en_US строк;
#                     обязателен -Locale (fr_FR|de_DE); -Status по умолчанию draft;
#                     wave_exclude.txt не применяется (только явный -Exclude).
# Примеры:
#   .\tools\run_wave.ps1 -Ids "2248,2250,2252"
#   .\tools\run_wave.ps1 -IdsFile wave_a.txt -Live
#   .\tools\run_wave.ps1 -Limit 10 -Scale 6 -Exclude "1239"
#   .\tools\run_wave.ps1 -Mode translate -Locale fr_FR -IdsFile book_ids.txt
#   .\tools\run_wave.ps1 -Mode translate -Locale de_DE -IdsFile book_ids.txt -Status draft -Live
param(
    [ValidateSet("adapt", "translate")]
    [string]$Mode = "adapt",
    [string]$Locale = "",
    [string]$Ids = "",
    [string]$IdsFile = "",
    [int]$Limit = 0,
    [switch]$Force,
    [switch]$Live,
    [string]$Exclude = "",
    [int]$Scale = 0,
    [ValidateSet("", "draft", "active")]
    [string]$Status = "",
    [switch]$Yes,
    [switch]$IgnoreQuota,
    [ValidateSet("gemini", "deepseek")]
    [string]$Provider = "gemini",
    [switch]$Pilot,
    [string]$MaxCostUsd = "",
    [string]$IdsOut = "",
    [switch]$AllowNewestFallback,
    [string]$PythonExe = "C:\kdp\shared\.venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

if ($Mode -eq "translate" -and -not $Locale) {
    throw "Для -Mode translate обязателен параметр -Locale (fr_FR или de_DE)."
}

if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw "Python из venv не найден: $PythonExe. Проверьте путь к виртуальному окружению (по умолчанию C:\kdp\shared\.venv\Scripts\python.exe)."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$helper = Join-Path $PSScriptRoot "wave_helper.py"
$excludeFile = Join-Path $repoRoot "wave_exclude.txt"

$prepArgs = @($helper, "prepare", "--mode", $Mode, "--exclude-file", $excludeFile, "--provider", $Provider)
if ($Locale)  { $prepArgs += @("--locale", $Locale) }
if ($Status)  { $prepArgs += @("--status", $Status) }
if ($Ids)     { $prepArgs += @("--ids", $Ids) }
if ($IdsFile) { $prepArgs += @("--ids-file", $IdsFile) }
if ($Limit -gt 0) { $prepArgs += @("--limit", "$Limit") }
if ($Force)   { $prepArgs += "--force" }
if ($Live)    { $prepArgs += "--live" }
if ($Exclude) { $prepArgs += @("--exclude", $Exclude) }
if ($Scale -gt 0) { $prepArgs += @("--scale", "$Scale") }
if ($IgnoreQuota) { $prepArgs += "--ignore-quota" }
if ($Pilot) { $prepArgs += "--pilot" }
if ($MaxCostUsd -ne "") { $prepArgs += @("--max-cost-usd", $MaxCostUsd) }

$prepJson = & $pythonExe @prepArgs
if ($LASTEXITCODE -ne 0) { throw "Не удалось подготовить параметры волны." }
$prep = $prepJson | ConvertFrom-Json

$modeText = if ($Pilot) { "PILOT" } elseif ($Live) { "LIVE" } else { "DRY_RUN" }
$idCount = if ($prep.ids.Count -gt 0) { "$($prep.ids.Count) ID" } else { "limit=$($prep.env.ADAPT_LIMIT)" }
$exclText = if ($prep.exclude.Count -gt 0) { ($prep.exclude -join ",") } else { "-" }
if ($Mode -eq "translate") {
    Write-Host "Волна [translate]: $modeText | provider=$Provider | locale=$Locale | status=$($prep.env.TRANSLATE_STATUS) | $idCount (recipe_rewrite.id en_US) | exclude=$exclText"
} else {
    $scaleText = if ($Scale -gt 0) { "$Scale" } else { "default" }
    Write-Host "Волна: $modeText | provider=$Provider | status=$($prep.env.ADAPT_STATUS) | $idCount | force=$([int]$Force.IsPresent) | scale=$scaleText | exclude=$exclText"
}

$wavesRoot = Join-Path $repoRoot "logs\waves"
New-Item -ItemType Directory -Force $wavesRoot | Out-Null
$dryMarker = Join-Path $wavesRoot ".last_dry_run_$($prep.signature)"
$cacheDir = Join-Path $repoRoot "gemini_cache"
$cacheEmpty = (-not (Test-Path $cacheDir)) -or ((Get-ChildItem -Path $cacheDir -Filter "*.json" -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0)

if ($Live -and (-not (Test-Path $dryMarker) -or $cacheEmpty) -and (-not $Yes)) {
    $ans = Read-Host "Dry-run с этими параметрами не найден или кэш пуст (будут платные вызовы API). Продолжить? (y/N)"
    if ($ans -notin @("y", "Y", "yes", "YES")) {
        Write-Host "Отменено пользователем."
        exit 0
    }
}

$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$waveDir = Join-Path $wavesRoot $ts
New-Item -ItemType Directory -Force $waveDir | Out-Null
$runLog = Join-Path $waveDir "run.log"
$summaryMd = Join-Path $waveDir "summary.md"

# Сохраняем и выставляем env только для дочернего запуска (.env не трогаем)
$savedEnv = @{}
$envMap = @{}
$prep.env.PSObject.Properties | ForEach-Object {
    $k = $_.Name
    $v = [string]$_.Value
    $savedEnv[$k] = [Environment]::GetEnvironmentVariable($k, "Process")
    $envMap[$k] = $v
    [Environment]::SetEnvironmentVariable($k, $v, "Process")
}
# В run_wave.ps1 полный лог идёт в run.log, а консоль фильтруется в ForEach-Object
foreach ($extraK in @("CONSOLE_VERBOSE", "LOG_FILE")) {
    $savedEnv[$extraK] = [Environment]::GetEnvironmentVariable($extraK, "Process")
}
[Environment]::SetEnvironmentVariable("CONSOLE_VERBOSE", "1", "Process")
[Environment]::SetEnvironmentVariable("LOG_FILE", "", "Process")

$exitCode = 0
$runStartedUtc = (Get-Date).ToUniversalTime()
try {
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    Push-Location $repoRoot
    try {
        if (Test-Path $runLog) { Remove-Item $runLog -Force }
        & $pythonExe -u rewr-transl.py 2>&1 | ForEach-Object {
            $line = $_.ToString()
            $line | Out-File -FilePath $runLog -Append -Encoding utf8
            if ($line -match "\| ERROR \|" -or $line -match "Прогресс:\s*\d+/\d+\s+рецептов" -or $line -match "Остановка волны:" -or $line -match "Остаток лимита Gemini:" -or $line -match "Достигнут месячный лимит Gemini" -or $line -match "\| WARNING \|.*(quota_state|IgnoreQuota|WAVE_IGNORE_QUOTA)") {
                Write-Host $line
            }
        }
        $exitCode = $LASTEXITCODE
    } finally {
        Pop-Location
        $ErrorActionPreference = $prevEAP
    }
} finally {
    foreach ($k in $savedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($k, $savedEnv[$k], "Process")
    }
}

if (-not $Live -and $exitCode -eq 0) {
    Set-Content -Path $dryMarker -Value $ts -Encoding utf8
}

$resumePreview = $Mode -eq "adapt" -and $prep.env.ADAPT_IDS -and -not $Force -and (-not $Live -or $Pilot)
if ($IdsOut -and -not $resumePreview) {
    $idsOutFull = if ([System.IO.Path]::IsPathRooted($IdsOut)) {
        [System.IO.Path]::GetFullPath($IdsOut)
    } else {
        [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $IdsOut))
    }
    $idsOutParent = Split-Path -Parent $idsOutFull
    if ($idsOutParent -and -not (Test-Path -LiteralPath $idsOutParent)) {
        New-Item -ItemType Directory -Force -Path $idsOutParent | Out-Null
    }
    $idsToWrite = @()
    if ($Live -and (-not $Pilot)) {
        $srcIdsPath = ""
        if (Test-Path -LiteralPath $runLog) {
            $logLines = Get-Content -LiteralPath $runLog -Encoding UTF8 -ErrorAction SilentlyContinue
            foreach ($ln in $logLines) {
                if ($ln -match "Файл ID для cost-nutrients:\s*(.+?)(?:\s*\(\d+\s*ID\))?\s*$") {
                    $candidate = $Matches[1].Trim()
                    if ($candidate) {
                        $srcIdsPath = if ([System.IO.Path]::IsPathRooted($candidate)) {
                            $candidate
                        } else {
                            Join-Path $repoRoot $candidate
                        }
                    }
                }
            }
        }
        $srcMissing = (-not $srcIdsPath -or -not (Test-Path -LiteralPath $srcIdsPath -PathType Leaf))
        if ($srcMissing -and -not $AllowNewestFallback) {
            Write-Warning "В run.log нет строки 'Файл ID для cost-nutrients:'; fallback на свежий файл ID выключен (включается -AllowNewestFallback). -IdsOut будет пустым."
        }
        if ($srcMissing -and $AllowNewestFallback) {
            $logsDir = Join-Path $repoRoot "logs"
            if (Test-Path -LiteralPath $logsDir -PathType Container) {
                $pattern = if ($Mode -eq "translate") {
                    "rewrite_ids_translate_${Locale}_*.txt"
                } else {
                    "rewrite_ids_adapt_*.txt"
                }
                $newest = Get-ChildItem -LiteralPath $logsDir -Filter $pattern -File -ErrorAction SilentlyContinue |
                    Where-Object { $_.LastWriteTimeUtc -ge $runStartedUtc } |
                    Sort-Object LastWriteTimeUtc -Descending |
                    Select-Object -First 1
                if ($newest) {
                    $srcIdsPath = $newest.FullName
                }
            }
        }
        if ($srcIdsPath -and (Test-Path -LiteralPath $srcIdsPath -PathType Leaf)) {
            $seenIds = New-Object 'System.Collections.Generic.HashSet[string]'
            foreach ($rawId in (Get-Content -LiteralPath $srcIdsPath -Encoding UTF8 -ErrorAction SilentlyContinue)) {
                $trimmedId = $rawId.Trim()
                if ($trimmedId -match "^\d+$" -and $seenIds.Add($trimmedId)) {
                    $idsToWrite += $trimmedId
                }
            }
        }
    }
    $idsPayload = if ($idsToWrite.Count -gt 0) { ($idsToWrite -join "`n") + "`n" } else { "" }
    $idsTmp = "$idsOutFull.tmp-$PID"
    try {
        [System.IO.File]::WriteAllText($idsTmp, $idsPayload, (New-Object System.Text.UTF8Encoding($false)))
        if (Test-Path -LiteralPath $idsOutFull -PathType Leaf) {
            [System.IO.File]::Replace($idsTmp, $idsOutFull, [NullString]::Value)
        } else {
            [System.IO.File]::Move($idsTmp, $idsOutFull)
        }
    } catch {
        if (Test-Path -LiteralPath $idsTmp) { Remove-Item -LiteralPath $idsTmp -Force -ErrorAction SilentlyContinue }
        throw
    }
    Write-Host "Файл ID для cost-nutrients: $idsOutFull"
}

$envJsonPath = Join-Path $waveDir "env.json"
$envJsonStr = ($envMap | ConvertTo-Json -Compress)
[System.IO.File]::WriteAllText($envJsonPath, $envJsonStr, (New-Object System.Text.UTF8Encoding($false)))

$prevEAPSum = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$sumOutput = & $pythonExe $helper summarize --summary $summaryMd --log $runLog --env-file $envJsonPath --exit-code $exitCode --ts $ts 2>&1
$sumExit = $LASTEXITCODE
$ErrorActionPreference = $prevEAPSum

if ($sumExit -ne 0) {
    $errReason = (($sumOutput | ForEach-Object { $_.ToString() }) -join " ").Trim()
    Write-Host "Сводка не создана: $errReason"
    if ($exitCode -eq 0) { $exitCode = $sumExit }
    exit $exitCode
}

$shortSummary = (($sumOutput | ForEach-Object { $_.ToString() }) -join "`n").Trim()
if ($shortSummary) {
    Write-Host $shortSummary
} else {
    Write-Host "Готово (exit $exitCode). Сводка: $summaryMd"
}
exit $exitCode

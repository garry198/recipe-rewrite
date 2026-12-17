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
    [switch]$Pilot
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = "1"

if ($Mode -eq "translate" -and -not $Locale) {
    throw "Для -Mode translate обязателен параметр -Locale (fr_FR или de_DE)."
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

$prepJson = python @prepArgs
if ($LASTEXITCODE -ne 0) { throw "Не удалось подготовить параметры волны." }
$prep = $prepJson | ConvertFrom-Json

$modeText = if ($Pilot) { "PILOT" } elseif ($Live) { "LIVE" } else { "DRY_RUN" }
$idCount = if ($prep.ids.Count -gt 0) { "$($prep.ids.Count) ID" } else { "limit=$($prep.env.ADAPT_LIMIT)" }
$exclText = if ($prep.exclude.Count -gt 0) { ($prep.exclude -join ",") } else { "-" }
if ($Mode -eq "translate") {
    Write-Host "Волна [translate]: $modeText | provider=$Provider | locale=$Locale | status=$($prep.env.TRANSLATE_STATUS) | $idCount (recipe_rewrite.id en_US) | exclude=$exclText"
} else {
    $scaleText = if ($Scale -gt 0) { "$Scale" } else { "default" }
    Write-Host "Волна: $modeText | provider=$Provider | $idCount | force=$([int]$Force.IsPresent) | scale=$scaleText | exclude=$exclText"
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
try {
    $prevEAP = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    Push-Location $repoRoot
    try {
        if (Test-Path $runLog) { Remove-Item $runLog -Force }
        python -u rewr-transl.py 2>&1 | ForEach-Object {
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

$envJsonPath = Join-Path $waveDir "env.json"
$envJsonStr = ($envMap | ConvertTo-Json -Compress)
[System.IO.File]::WriteAllText($envJsonPath, $envJsonStr, (New-Object System.Text.UTF8Encoding($false)))

$prevEAPSum = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$sumOutput = python $helper summarize --summary $summaryMd --log $runLog --env-file $envJsonPath --exit-code $exitCode --ts $ts 2>&1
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

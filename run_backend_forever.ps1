param(
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8000,
    [int]$RestartDelaySeconds = 3
)

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir
$logFile = Join-Path $scriptDir "backend_forever.log"
$mutexName = "Local\SmartFarmBackendForever"
$mutex = New-Object System.Threading.Mutex($false, $mutexName)
$hasHandle = $false

function Write-BackendLog {
    param([string]$Message)
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Message"
    Write-Host $line
    Add-Content -Path $logFile -Value $line
}

try {
    $hasHandle = $mutex.WaitOne(0, $false)
    if (-not $hasHandle) {
        Write-BackendLog "Another backend watchdog instance is already running. Exiting."
        exit 0
    }

    while ($true) {
        $env:HOST = $HostAddress
        $env:PORT = [string]$Port
        $env:UVICORN_RELOAD = "0"

        Write-BackendLog "Starting backend on http://$HostAddress`:$Port"
        python backend.py
        $exitCode = $LASTEXITCODE

        Write-BackendLog "Backend exited with code $exitCode. Restarting in $RestartDelaySeconds second(s)..."
        Start-Sleep -Seconds $RestartDelaySeconds
    }
}
finally {
    if ($hasHandle -and $mutex) {
        $mutex.ReleaseMutex() | Out-Null
    }
    if ($mutex) {
        $mutex.Dispose()
    }
}

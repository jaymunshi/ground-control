# CPU-only Qwen speed + heat test: llama-bench with the GPU off (-ngl 0), temperatures logged every 10 s.
# Aborts the bench if the main sensor passes $MaxC.   cpu_bench.ps1 [-Threads 1] [-MaxC 85]
param([int]$Threads = 1, [int]$MaxC = 85)
if (-not $env:GC_QWEN_DIR -or -not $env:LLAMA_CPP_DIR) { throw 'set GC_QWEN_DIR and LLAMA_CPP_DIR first' }
$m = Join-Path $env:GC_QWEN_DIR 'Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf'
$exe = Join-Path $env:LLAMA_CPP_DIR 'llama-bench.exe'
$out = Join-Path $env:USERPROFILE "colleague\cpu_bench_t$Threads.txt"
function Get-Temp { (Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation |
    Where-Object Name -like '*THRM*').HighPrecisionTemperature / 10 - 273.15 }
"start temp {0:N1} C" -f (Get-Temp)
$p = Start-Process -FilePath $exe -ArgumentList @('-m', $m, '-ngl', '0', '-dev', 'none', '-t', "$Threads", '-p', '512', '-n', '128', '-r', '1', '-o', 'md') `
     -RedirectStandardOutput $out -RedirectStandardError "$out.err" -WindowStyle Hidden -PassThru
$sw = [Diagnostics.Stopwatch]::StartNew(); $peak = 0
while (-not $p.HasExited -and $sw.Elapsed.TotalMinutes -lt 30) {
    Start-Sleep 5
    $t = Get-Temp; if ($t -gt $peak) { $peak = $t }
    "{0,4:N0}s  {1:N1} C" -f $sw.Elapsed.TotalSeconds, $t
    if ($t -gt $MaxC) { Stop-Process -Id $p.Id -Force; "ABORT: over $MaxC C" }
}
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force; "ABORT: 30 min cap" }
"peak {0:N1} C, {1:N0} s" -f $peak, $sw.Elapsed.TotalSeconds
Get-Content $out

# Qwen4-35B-A3B on llama.cpp for the colleague's LOCAL brain (Anthropic-style endpoint at /v1/messages).
# Single-threaded pools (Z13 rule). Stop it when the run ends: Stop-Process -Id <pid printed below>.
param([int]$Ctx = 131072, [int]$Port = 8091)
# Set GC_QWEN_DIR (folder with the GGUF + mmproj) and LLAMA_CPP_DIR (folder with llama-server.exe).
if (-not $env:GC_QWEN_DIR -or -not $env:LLAMA_CPP_DIR) { throw 'set GC_QWEN_DIR and LLAMA_CPP_DIR first' }
$m = $env:GC_QWEN_DIR
$exe = Join-Path $env:LLAMA_CPP_DIR 'llama-server.exe'
$log = Join-Path $env:USERPROFILE 'colleague\qwen-server.log'
$a = @('-m', "$m\Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", '--mmproj', "$m\mmproj-BF16.gguf",
  '-ngl', '99', '-fa', 'on', '-c', "$Ctx", '--parallel', '1', '--jinja', '--alias', 'qwen', '--reasoning-budget', '2048', '--reasoning-budget-message', '"Enough thinking. Act now with one tool call."',
  '--threads', '1', '--threads-batch', '1', '--threads-http', '1',
  '--host', '127.0.0.1', '--port', "$Port", '--no-webui')
try { if ((Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 2).status -eq 'ok') {
  $old = Get-Process llama-server -ErrorAction SilentlyContinue | Select-Object -First 1
  "qwen ready pid=$($old.Id) port=$Port (already running)"; exit 0 } } catch { }
$p = Start-Process -FilePath $exe -ArgumentList $a -RedirectStandardError $log -RedirectStandardOutput "$log.out" -WindowStyle Hidden -PassThru
for ($i = 0; $i -lt 120; $i++) {
  Start-Sleep 2
  try { if ((Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 2).status -eq 'ok') { "qwen ready pid=$($p.Id) port=$Port"; exit 0 } } catch { }
  if ($p.HasExited) { throw "llama-server exited; see $log" }
}
throw "qwen not ready after 4 min; pid=$($p.Id); see $log"

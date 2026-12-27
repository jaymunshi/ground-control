# Record the VM's own screen from Hyper-V thumbnails -> mp4. Works while the host is locked (no desktop capture).
#   vm_record.ps1 -Out <file.mp4> -Stop <stopfile> [-Fps 2]   ends when the stop file appears (or after 8 h)
param([Parameter(Mandatory = $true)][string]$Out, [Parameter(Mandatory = $true)][string]$Stop,
      [int]$Fps = 2, [string]$Name = 'gc-office')
$ErrorActionPreference = 'Stop'
$ns = 'root\virtualization\v2'
$ff = if ($env:GC_FFMPEG) { $env:GC_FFMPEG } else { 'ffmpeg' }
$w = 1600; $h = 900
$vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
$vssd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_VirtualSystemSettingData |
        Where-Object { $_.VirtualSystemType -eq 'Microsoft:Hyper-V:System:Realized' }
$svc = Get-CimInstance -Namespace $ns -ClassName Msvm_VirtualSystemManagementService
$psi = New-Object Diagnostics.ProcessStartInfo $ff
$psi.Arguments = "-y -loglevel error -f rawvideo -pix_fmt rgb565le -s ${w}x${h} -framerate $Fps -i - " +
                 "-c:v libx264 -preset ultrafast -crf 26 -pix_fmt yuv420p -threads 1 " +
                 "-movflags +frag_keyframe+empty_moov `"$Out`""
$psi.UseShellExecute = $false; $psi.RedirectStandardInput = $true; $psi.CreateNoWindow = $true
# .NET Framework writes Console.InputEncoding's preamble into stdin: with UTF-8 input that is a 3-byte BOM,
# which shifts every rgb565 pixel and scrambles the colours (12-25). A BOM-free encoding writes nothing.
try { [Console]::InputEncoding = New-Object Text.UTF8Encoding $false } catch { }
$p = [Diagnostics.Process]::Start($psi)
$s = $p.StandardInput.BaseStream
$frame = $w * $h * 2
$last = $null
$deadline = (Get-Date).AddHours(8)
$sw = [Diagnostics.Stopwatch]::StartNew(); $n = 0
while (-not (Test-Path $Stop) -and (Get-Date) -lt $deadline -and -not $p.HasExited) {
    try {
        $r = Invoke-CimMethod -InputObject $svc -MethodName GetVirtualSystemThumbnailImage `
             -Arguments @{ TargetSystem = $vssd; WidthPixels = [uint16]$w; HeightPixels = [uint16]$h }
        if ($r.ReturnValue -eq 0 -and $r.ImageData.Length -ge $frame) { $last = [byte[]]$r.ImageData }
    } catch { }   # VM saved or busy: repeat the last frame
    if ($last) { $s.Write($last, 0, $frame); $s.Flush() }
    $n++
    $wait = [int]($n * 1000 / $Fps - $sw.ElapsedMilliseconds)
    if ($wait -gt 0) { Start-Sleep -Milliseconds $wait }
}
$s.Close()
$p.WaitForExit(60000) | Out-Null
"frames $n -> $Out"

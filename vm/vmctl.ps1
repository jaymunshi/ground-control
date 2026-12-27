# Drive a Hyper-V VM without its window: screenshot, keys, text. Needs Hyper-V Administrators.
#   vmctl.ps1 shot <out.png> | key <VK,...> | text "<text>" | bootcd
param([Parameter(Mandatory = $true)][string]$Cmd, [string]$Arg = '', [string]$Name = 'gc-office')
$ErrorActionPreference = 'Stop'
$ns = 'root\virtualization\v2'
$vm = Get-CimInstance -Namespace $ns -ClassName Msvm_ComputerSystem -Filter "ElementName='$Name'"
if (-not $vm) { throw "VM $Name not found" }

function Get-Kbd { Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_Keyboard }

function Save-Shot([string]$out) {
    $vssd = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_VirtualSystemSettingData |
            Where-Object { $_.VirtualSystemType -eq 'Microsoft:Hyper-V:System:Realized' }
    $svc = Get-CimInstance -Namespace $ns -ClassName Msvm_VirtualSystemManagementService
    $w = 1600; $h = 900
    $r = Invoke-CimMethod -InputObject $svc -MethodName GetVirtualSystemThumbnailImage `
         -Arguments @{ TargetSystem = $vssd; WidthPixels = [uint16]$w; HeightPixels = [uint16]$h }
    if ($r.ReturnValue -ne 0) { throw "thumbnail failed: $($r.ReturnValue)" }
    $raw = [byte[]]$r.ImageData
    [IO.File]::WriteAllBytes("$out.raw", $raw)
    $py = if ($env:GC_PYTHON) { $env:GC_PYTHON } else { 'python' }
    & $py -I (Join-Path $PSScriptRoot 'raw2png.py') "$out.raw" $out $w $h
    Remove-Item "$out.raw"
    "saved $out"
}

switch ($Cmd) {
    'shot' { Save-Shot $Arg }
    'key' {
        $k = Get-Kbd
        foreach ($code in $Arg.Split(',')) {
            $r = Invoke-CimMethod -InputObject $k -MethodName TypeKey -Arguments @{ keyCode = [uint32]$code.Trim() }
            if ($r.ReturnValue -ne 0) { throw "TypeKey $code failed: $($r.ReturnValue)" }
            Start-Sleep -Milliseconds 150
        }
        "keys sent: $Arg"
    }
    'combo' {
        # combo "18+78" = hold Alt, tap N
        $k = Get-Kbd
        $mods, $key = $Arg.Split('+')[0..($Arg.Split('+').Count - 2)], $Arg.Split('+')[-1]
        foreach ($m in $mods) { Invoke-CimMethod -InputObject $k -MethodName PressKey -Arguments @{ keyCode = [uint32]$m } | Out-Null }
        Invoke-CimMethod -InputObject $k -MethodName TypeKey -Arguments @{ keyCode = [uint32]$key } | Out-Null
        foreach ($m in $mods) { Invoke-CimMethod -InputObject $k -MethodName ReleaseKey -Arguments @{ keyCode = [uint32]$m } | Out-Null }
        "combo sent: $Arg"
    }
    'click' {
        # click "x,y" in guest screen pixels (screenshots are 1024x768 = guest size)
        $x, $y = $Arg.Split(',') | ForEach-Object { [int]$_ }
        $m = Get-CimAssociatedInstance -InputObject $vm -ResultClassName Msvm_SyntheticMouse
        Invoke-CimMethod -InputObject $m -MethodName SetAbsolutePosition -Arguments @{ horizontalPosition = [int32]$x; verticalPosition = [int32]$y } | Out-Null
        Start-Sleep -Milliseconds 200
        $r = Invoke-CimMethod -InputObject $m -MethodName ClickButton -Arguments @{ buttonIndex = [uint32]1 }
        "click $x,$y -> $($r.ReturnValue)"
    }
    'type' {
        # type text key by key (consoles ignore TypeText). US layout.
        $k = Get-Kbd
        $shifted = @{ ':' = 0xBA; '"' = 0xDE; '_' = 0xBD; '|' = 0xDC; '?' = 0xBF; '>' = 0xBE; '<' = 0xBC; '+' = 0xBB; '(' = 0x39; ')' = 0x30; '$' = 0x34; '*' = 0x38; '&' = 0x37; '%' = 0x35; '!' = 0x31; '@' = 0x32; '#' = 0x33; '{' = 0xDB; '}' = 0xDD; '~' = 0xC0 }
        $plain = @{ ' ' = 0x20; '-' = 0xBD; '.' = 0xBE; '\' = 0xDC; '/' = 0xBF; ';' = 0xBA; "'" = 0xDE; ',' = 0xBC; '=' = 0xBB; '[' = 0xDB; ']' = 0xDD; '`' = 0xC0 }
        foreach ($ch in $Arg.ToCharArray()) {
            $c = [string]$ch; $shift = $false
            if ($c -cmatch '[a-z]') { $vk = [int][char]$c.ToUpper() }
            elseif ($c -cmatch '[A-Z]') { $vk = [int][char]$c; $shift = $true }
            elseif ($c -match '[0-9]') { $vk = [int][char]$c }
            elseif ($plain.ContainsKey($c)) { $vk = $plain[$c] }
            elseif ($shifted.ContainsKey($c)) { $vk = $shifted[$c]; $shift = $true }
            else { throw "cannot type '$c'" }
            if ($shift) { Invoke-CimMethod -InputObject $k -MethodName PressKey -Arguments @{ keyCode = [uint32]0x10 } | Out-Null }
            Invoke-CimMethod -InputObject $k -MethodName TypeKey -Arguments @{ keyCode = [uint32]$vk } | Out-Null
            if ($shift) { Invoke-CimMethod -InputObject $k -MethodName ReleaseKey -Arguments @{ keyCode = [uint32]0x10 } | Out-Null }
        }
        "typed $($Arg.Length) chars"
    }
    'text' {
        $r = Invoke-CimMethod -InputObject (Get-Kbd) -MethodName TypeText -Arguments @{ asciiText = $Arg }
        if ($r.ReturnValue -ne 0) { throw "TypeText failed: $($r.ReturnValue)" }
        "text sent"
    }
    'bootcd' {
        Restart-VM -Name $Name -Force
        $deadline = (Get-Date).AddSeconds(25)
        while ((Get-Date) -lt $deadline) {
            try { Invoke-CimMethod -InputObject (Get-Kbd) -MethodName TypeKey -Arguments @{ keyCode = [uint32]0x20 } | Out-Null } catch { }
            Start-Sleep -Milliseconds 400
        }
        "restarted, Space held for 25 s"
    }
    default { throw "unknown command $Cmd" }
}

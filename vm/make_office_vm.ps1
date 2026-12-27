# Creates the agent's persistent "office PC": a Hyper-V Windows 11 VM.
# Run ONCE in an ADMIN PowerShell:  powershell -ExecutionPolicy Bypass -File make_office_vm.ps1 -Iso <path to the .iso>
# 8 GB RAM, 4 cores, 64 GB disk (grows as used), Default Switch (private NAT), TPM + Secure Boot for Windows 11.
param(
    [Parameter(Mandatory = $true)][string]$Iso,
    [string]$Name = 'gc-office',
    [string]$Root = (Join-Path $env:USERPROFILE 'VMs'),
    [int]$Cpus = 4,
    [long]$MemoryBytes = 8GB,
    [long]$DiskBytes = 64GB
)
$ErrorActionPreference = 'Stop'
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this in an ADMIN PowerShell.' }
if (-not (Test-Path $Iso)) { throw "ISO not found: $Iso" }
if (Get-VM -Name $Name -ErrorAction SilentlyContinue) { throw "A VM named $Name already exists; nothing changed." }

$dir = Join-Path $Root $Name
New-Item -ItemType Directory -Force $dir | Out-Null
$vhd = Join-Path $dir "$Name.vhdx"

New-VM -Name $Name -Generation 2 -MemoryStartupBytes $MemoryBytes -Path $Root -NewVHDPath $vhd `
       -NewVHDSizeBytes $DiskBytes -SwitchName 'Default Switch' | Out-Null
Set-VM -Name $Name -ProcessorCount $Cpus -StaticMemory -AutomaticCheckpointsEnabled $false `
       -AutomaticStartAction Nothing -AutomaticStopAction ShutDown
Set-VMFirmware -VMName $Name -SecureBootTemplate 'MicrosoftWindows'
Set-VMKeyProtector -VMName $Name -NewLocalKeyProtector
Enable-VMTPM -VMName $Name
Add-VMDvdDrive -VMName $Name -Path $Iso
$dvd = Get-VMDvdDrive -VMName $Name
Set-VMFirmware -VMName $Name -FirstBootDevice $dvd
Enable-VMIntegrationService -VMName $Name -Name 'Guest Service Interface'

# Let the normal (non-admin) user start, stop and connect to VMs from now on.
$user = "$env:USERDOMAIN\$env:USERNAME"
$group = (New-Object Security.Principal.SecurityIdentifier 'S-1-5-32-578').Translate([Security.Principal.NTAccount]).Value
if (-not (Get-LocalGroupMember -SID 'S-1-5-32-578' -ErrorAction SilentlyContinue | Where-Object Name -eq $user)) {
    Add-LocalGroupMember -SID 'S-1-5-32-578' -Member $user
    Write-Host "Added $user to $group (takes effect after you sign out and in)."
}

Start-VM -Name $Name
Start-Process vmconnect.exe -ArgumentList 'localhost', $Name
Write-Host "VM $Name started. In its window: press a key when it says 'Press any key to boot from CD or DVD', then install Windows."

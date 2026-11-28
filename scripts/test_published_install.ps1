[CmdletBinding()]
param([string]$Tag = 'v1.0.0-rc.5-build.f83ffb94805d', [switch]$Attended)
# Invoke as a script in 64-bit Windows PowerShell 5.1. No development tools required.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'recipient_media.ps1')
$hosted = $env:GITHUB_ACTIONS -ceq 'true'
$ids = @('dotnet10','webview2','omp_runtime','powershell7','d2coding_propo','hwp_security')
$s = [ordered]@{ runner='physical_or_vm'; os_version='unknown'; os_type='unknown'; desktop='unknown'; fresh='unknown'; tag=$null; commit=$null; zip_sha256=$null; exe_sha256=$null;
    media='not_started'; check='not_started'; check_exit=$null; install='not_started'; install_exit=$null; vcpp_x64=$null; requirements=[ordered]@{}; setup='not_started';
    installed_files='not_started'; normal_launch='not_started'; synthetic_preview='not_started'; managed_omp='not_started'; normal_close='not_started'; stage='host'; reason=$null; result='stopped' }
foreach ($id in $ids) { $s.requirements[$id] = $null }
$root = $null; $locks = @(); $code = 1
function ActiveDesktop {
    # Read the input desktop only; never switch, unlock, or inspect other windows.
    Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class RecipientDesktop {
 [DllImport("user32")] static extern IntPtr OpenInputDesktop(int f, bool i, int access);
 [DllImport("user32")] static extern IntPtr GetThreadDesktop(uint id);
 [DllImport("kernel32")] static extern uint GetCurrentThreadId();
 [DllImport("user32", CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr h,int n,StringBuilder b,int len,out int used);
 [DllImport("user32")] static extern bool CloseDesktop(IntPtr h);
 static string Name(IntPtr h) { var b = new StringBuilder(256); int u; return GetUserObjectInformation(h,2,b,b.Capacity*2,out u) ? b.ToString() : null; }
 public static bool Active() { var h=OpenInputDesktop(0,false,1); if(h==IntPtr.Zero)return false;
  try { return Name(h)=="Default" && Name(GetThreadDesktop(GetCurrentThreadId()))=="Default"; } finally { CloseDesktop(h); } }
}
'@
    return [Environment]::UserInteractive -and [RecipientDesktop]::Active()
}
function FreshRoot {
    $parent = [IO.DirectoryInfo]::new([Environment]::GetFolderPath('LocalApplicationData'))
    for ($d=$parent; $null -ne $d; $d=$d.Parent) { Require (($d.Attributes -band [IO.FileAttributes]::ReparsePoint) -eq 0) }
    $acl = [Security.AccessControl.DirectorySecurity]::new(); $acl.SetAccessRuleProtection($true,$false)
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $rule = [Security.AccessControl.FileSystemAccessRule]::new($owner,'FullControl','ContainerInherit,ObjectInherit','None','Allow')
    $acl.AddAccessRule($rule); $acl.SetOwner($owner)
    $name = 'HWPRecipient-' + [guid]::NewGuid().ToString('N')
    Require (!(Test-Path -LiteralPath (Join-Path $parent.FullName $name)))
    return $parent.CreateSubdirectory($name,$acl).FullName
}
function Child([string]$label,[string[]]$argv,[int]$seconds,[bool]$prepared,[bool]$isolate) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = Join-Path $PSHOME 'powershell.exe'; $info.WorkingDirectory = $root; $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    # Match the shipped CMD's process-local script policy; Group Policy still wins.
    $info.Arguments = -join $(foreach ($a in (@('-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File') + $argv)) {
        Require (!$a.Contains('"') -and !$a.EndsWith('\')); '"' + $a + '" '
    })
    $vars = $info.EnvironmentVariables; $vars.Clear()
    foreach ($key in @('SystemRoot','WINDIR','SystemDrive','OS','ProgramFiles','ProgramFiles(x86)','ProgramW6432','ProgramData','PROCESSOR_ARCHITECTURE','NUMBER_OF_PROCESSORS','USERNAME','USERDOMAIN','SESSIONNAME','USERPROFILE','HOMEDRIVE','HOMEPATH','LOCALAPPDATA','APPDATA','TEMP','TMP','COMSPEC','DOTNET_ROOT_X64','DOTNET_ROOT')) {
        $v = [Environment]::GetEnvironmentVariable($key); if ($v) { $vars[$key] = $v }
    }
    $vars['PATH'] = [Environment]::SystemDirectory + ';' + $env:WINDIR + ';' + $PSHOME
    $vars['PSModulePath'] = Join-Path $PSHOME 'Modules'
    if ($prepared) { $vars['HWP_REVIEW_REQUIRE_PREPARED']='1' }
    if ($isolate) {
        foreach ($key in @('LOCALAPPDATA','APPDATA','HOME','TEMP')) { $dir=Join-Path $root $key; $null=New-Item -ItemType Directory -Path $dir; $vars[$key]=$dir }
        $vars['TMP']=$vars['TEMP']; $vars['OMP_SKIP_SETUP']='1'
    }
    $out = [IO.File]::Open((Join-Path $root "$label.stdout"),'CreateNew','Write','Read'); $err = [IO.File]::Open((Join-Path $root "$label.stderr"),'CreateNew','Write','Read')
    $p = [Diagnostics.Process]::new(); $p.StartInfo=$info
    try {
        Require $p.Start(); $s[$label]='started'
        $a=$p.StandardOutput.BaseStream.CopyToAsync($out); $b=$p.StandardError.BaseStream.CopyToAsync($err)
        if (!$p.WaitForExit($seconds*1000)) { $s[$label]='timeout'; throw 'Stopped without killing the installer/observer' }
        Require ([Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($a,$b),10000))
        return $p.ExitCode
    } finally { $p.Dispose(); $out.Dispose(); $err.Dispose() }
}
function Operation($op) {
    $argsForKit = @($installer,'-Operation',$op,'-SourceDirectory',$kit,'-InstallDirectory',$install,'-ShortcutDirectory',$shortcut,'-LogDirectory',$logs,'-RegistrySubKey',$subkey)
    $time = if ($Attended -and $op -ceq 'Install') { 1800 } else { 180 }
    $label = $op.ToLowerInvariant(); $exitCode = Child $label $argsForKit $time (!$Attended) $false
    $s["${label}_exit"] = $exitCode; $s[$label] = 'failed'
    $r = JsonFile (Join-Path $root "$label.stdout")
    Require ($r.contract -ceq 'hwp-install-operation-v1' -and $r.operation -ceq $label -and $r.exit_code -eq $exitCode -and $r.install_directory -ceq $install -and $r.app_launched -is [bool] -and !$r.app_launched)
    if ($op -ceq 'Install') {
        Require ([IO.Path]::GetDirectoryName($r.log_directory) -ceq $logs)
        if ((Test-Path -LiteralPath (Join-Path $r.log_directory 'setup-requirements.stdout.txt'))) { $s.setup='invoked' }
        if ($exitCode -eq 5 -and ([string]$r.detail).StartsWith('Microsoft Visual C++ Redistributable v14 (x64)')) { $s.vcpp_x64=$false }
        foreach ($file in @('requirements-before.json','requirements-after.json')) {
            $f = Join-Path $r.log_directory $file
            if (!(Test-Path -LiteralPath $f)) { continue }
            $req = JsonFile $f; Require ($req.contract -ceq 'hwp-requirements-status-v2'); Keys $req.components $ids
            $s.vcpp_x64=$true
            foreach ($id in $ids) {
                $row=$req.components.$id; Require ($row.required -is [bool] -and $row.installed -is [bool])
                $s.requirements[$id] = if (!$row.required) { 'not_applicable' } else { $row.installed }
            }
        }
    }
    if ($exitCode -ne 0) { throw 'Shipped operation stopped' }
    $isInstall = $op -ceq 'Install'; $expected = if ($isInstall) { 'installed' } else { 'payload_valid_no_mutation' }
    Require ($r.status -ceq $expected -and $r.prerequisites_checked -is [bool] -and $r.prerequisites_checked -eq $isInstall -and $r.retained.Count -eq 0)
    $s[$label]=$expected
}
try {
    Require ($PSVersionTable.PSVersion.Major -eq 5 -and $PSVersionTable.PSVersion.Minor -eq 1 -and [Environment]::Is64BitProcess -and $env:PROCESSOR_ARCHITECTURE -ceq 'AMD64')
    if ($hosted) { Require (!$Attended -and $env:RUNNER_ENVIRONMENT -ceq 'github-hosted' -and $env:GITHUB_REPOSITORY -ceq $repo); $s.runner='github-hosted/windows-2025/x64' }
    $os = Get-CimInstance Win32_OperatingSystem -Property Version,ProductType
    Require ($os.Version -cmatch '\A[0-9]+\.[0-9]+\.[0-9]+\z'); $s.os_version=$os.Version
    $s.os_type = if ($os.ProductType -eq 1) { 'workstation' } elseif ($os.ProductType -eq 3) { 'server' } else { 'other' }
    try { $s.desktop=ActiveDesktop } catch { $s.desktop=$null } # Does not gate the shipped installer.
    $root=FreshRoot
    $s.stage='fresh_install_check'; $local=[Environment]::GetFolderPath('LocalApplicationData'); $programs=[Environment]::GetFolderPath('Programs')
    $previous = @((Join-Path $local 'Programs\HWPReview'),(Join-Path $programs 'HWPReview'),(Join-Path $local 'HWPReview\InstallRuns'),
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\HWPReview','HKCU:\Software\HWPReview\InstallerSmoke')
    $s.fresh = !(@($previous | Where-Object { Test-Path -LiteralPath $_ }).Count); Require $s.fresh
    $s.stage='public_release'; $s.media='started'; $m=Receive-Release $Tag
    $s.tag=$Tag; $s.commit=$m.commit; $s.zip_sha256=$m.zipHash; $s.exe_sha256=$m.exe.sha256
    $kit=Join-Path $root 'kit'; Expand-Received $m $kit
    $installer=Join-Path $kit 'Install-HWPReview.ps1'; $raw="https://raw.githubusercontent.com/$repo/$($m.commit)"
    $reference=Join-Path $root 'release-installer.ps1'; Receive "$raw/packaging/Install-HWPReview.ps1" $reference 256KB
    foreach ($f in @($installer,(Join-Path $kit 'HWPReview.exe'))) { $locks += [IO.File]::Open($f,'Open','Read','Read') }
    Require ((Digest $installer) -ceq (Digest $reference) -and (Digest (Join-Path $kit 'HWPReview.exe')) -ceq $m.exe.sha256)
    # Only the reviewed installer implementation may exercise its prepared-only switch.
    Require ((Digest $reference) -ceq (Digest (Join-Path $PSScriptRoot '..\packaging\Install-HWPReview.ps1')))
    $s.media='verified'; $id=[guid]::NewGuid().ToString('N'); $subkey="Software\HWPReview\InstallerSmoke\$id"
    $install=Join-Path $root 'install'; $shortcut=Join-Path $root 'shortcut'; $logs=Join-Path $root 'install-logs'
    $s.stage='check'; Operation Check
    $s.stage='install'; Operation Install
    $s.stage='installed_bytes'; $s.installed_files='checking'
    $receipt=JsonFile (Join-Path $install 'INSTALL-RECEIPT.json'); $link=Join-Path $shortcut 'HWP Editor.lnk'
    Require ($receipt.contract -ceq 'hwp-user-install-receipt-v2' -and $receipt.version -ceq $m.version -and $receipt.install_directory -ceq $install -and
        $receipt.registry_subkey -ceq $subkey -and $receipt.shortcut_directory -ceq $shortcut -and $receipt.log_directory -ceq $logs -and
        $receipt.manifest_sha256 -ceq (Digest (Join-Path $kit 'INSTALL-MANIFEST.json')) -and $receipt.shortcut_sha256 -ceq (Digest $link))
    $reg=Get-ItemProperty -LiteralPath "HKCU:\$subkey"; Require ($reg.InstallLocation -ceq $install -and $reg.HWPReviewInstallId -ceq $receipt.install_id)
    $sourceFiles=@(Get-ChildItem -LiteralPath $kit -File -Recurse | Where-Object { $_.FullName -ine (Join-Path $kit 'SHA256SUMS.txt') })
    Require (@(Get-ChildItem -LiteralPath $install -File -Recurse).Count -eq $sourceFiles.Count+1)
    foreach ($f in $sourceFiles) { Require ((Digest $f.FullName) -ceq (Digest (Join-Path $install $f.FullName.Substring($kit.Length+1)))) }
    $exe=Join-Path $install 'HWPReview.exe'; $locks += [IO.File]::Open($exe,'Open','Read','Read'); Require ((Digest $exe) -ceq $m.exe.sha256); $s.installed_files='verified'
    $s.stage='interactive_desktop'; Require ($s.desktop -and (ActiveDesktop))
    $s.stage='normal_launch'; $obs=Join-Path $root 'release_install_observe.ps1'; Receive "$raw/scripts/release_install_observe.ps1" $obs 128KB
    $locks += [IO.File]::Open($obs,'Open','Read','Read'); Require ((Digest $obs) -ceq (Digest (Join-Path $PSScriptRoot 'release_install_observe.ps1')))
    $deps=PublicJson "$raw/packaging/windows-dependencies.json" 'dependencies.json'; $omp=@($deps.components | Where-Object id -CEQ 'omp_runtime')
    Require ($omp.Count -eq 1 -and $omp[0].version -cmatch '\A([0-9]+\.[0-9]+\.[0-9]+) / ([0-9]+\.[0-9]+\.[0-9]+)\z')
    $managed=Join-Path $local "HWPReview\Dependencies\Bun-$($Matches[1])-OMP-$($Matches[2])"
    $baseline=PublicJson "$raw/packaging/omp-runtime.json" 'omp-runtime.json'
    $workspace=Join-Path $root "Synthetic-$id"; $null=New-Item -ItemType Directory -Path $workspace
    $fixture=Join-Path $workspace 'document.hwpx'; [IO.File]::WriteAllBytes($fixture,[Convert]::FromBase64String([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'recipient-blank.hwpx.b64')))); $initial=Digest $fixture
    # Same metadata selection order as the release's locate_dotnet(). The EXE
    # validates the host and frameworks; this observer never invokes a probe.
    $dotroot=$env:DOTNET_ROOT_X64
    if (!$dotroot) { $dotroot=$env:DOTNET_ROOT }
    if (!$dotroot) {
        $dotkey=[Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SOFTWARE\dotnet\Setup\InstalledVersions\x64')
        if ($dotkey) { try { $dotroot=$dotkey.GetValue('InstallLocation') } finally { $dotkey.Dispose() } }
    }
    if (!$dotroot) { $dotroot=Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'dotnet' }
    Require ($dotroot -match '^[A-Z]:\\'); $dotnet=[IO.Path]::GetFullPath((Join-Path $dotroot 'dotnet.exe'))
    $obsExit=Child 'normal_launch' @($obs,'-Exe',$exe,'-Workspace',$workspace,'-Managed',$managed,'-Dotnet',$dotnet,'-OutputRoot',$root) 240 $true $true
    Require ($obsExit -eq 0); $w=JsonFile (Join-Path $root 'observed-window.json')
    Require ($w.contract -ceq 'hwp-owned-installed-window-v1' -and $w.exe -ceq $exe -and $w.managed -ceq $managed -and $w.remaining_descendants -eq 0 -and $w.normal_descendant_exits -ge 5)
    foreach ($p in @('app','host','wpf','omp','bun')) { Require ($w.exit_codes.$p -eq 0 -and $w.pids.$p -gt 0) }
    foreach ($p in @('omp','bun')) { $pin=@($baseline.files | Where-Object relative_path -CEQ "bin/$p.exe"); Require ($pin.Count -eq 1 -and $w."${p}_sha256" -ceq $pin[0].sha256) }
    $history=Join-Path $workspace '.hwpreview\history'; $idx=@(Get-ChildItem -LiteralPath $history -File -Filter 'index.json' -Recurse); Require ($idx.Count -eq 1)
    $index=JsonFile $idx[0].FullName; $backup=Join-Path $workspace ".hwpreview\originals\$initial.hwpx"
    Require ($index.schema -ceq 'hwp-live-history-v1' -and $index.relative_path -ceq 'document.hwpx' -and $index.original_sha256 -ceq $initial -and $index.original_path -ceq $backup -and $index.checkpoints.Count -eq 1)
    $row=$index.checkpoints[0]; Require ($row.reason -ceq 'initial' -and $row.sha256 -ceq $initial -and $row.file -cmatch '\A[0-9]{8}-[0-9]{6}-[0-9]{6}-[a-f0-9]{12}\.hwpx\z')
    foreach ($f in @($fixture,$backup,(Join-Path $idx[0].Directory.FullName $row.file))) { Require ((Digest $f) -ceq $initial) }
    $s.normal_launch='verified'; $s.synthetic_preview='verified'; $s.managed_omp='verified'; $s.normal_close='verified'; $s.stage='complete'; $s.result='passed'; $code=0
} catch {
    $s.reason = if ($s.vcpp_x64 -is [bool] -and !$s.vcpp_x64) { 'vc_x64_missing_old_or_unverifiable' }
        elseif ($s.install_exit -eq 1602) { 'user_canceled' } elseif ($s.install_exit -eq 3010) { 'reboot_required' }
        elseif ($s.install_exit -eq 5 -and $s.requirements.Values -contains $false) { 'missing_prerequisites' }
        elseif ($s.stage -ceq 'interactive_desktop') { 'active_desktop_required' }
        elseif ($s.stage -ceq 'public_release') { 'release_download_or_binding_failed' }
        else { 'stage_not_verified' }
    if ($Attended -and $s.install -in @('started','timeout')) { $s.setup='not_verified' }
    if ($root) { [IO.File]::WriteAllText((Join-Path $root 'stopped-private.txt'),$_.ToString()+"`n"+$_.ScriptStackTrace) }
    if ($s.normal_launch -in @('started','timeout')) {
        $s.synthetic_preview='not_verified'; $s.managed_omp='not_verified'; $s.normal_close='not_verified'
        if (Test-Path -LiteralPath (Join-Path $root 'before-close.json')) { $s.synthetic_preview='observed_before_close'; $s.managed_omp='observed_before_close' }
    }
} finally {
    foreach ($lock in $locks) { $lock.Dispose() }
    $summary=$s | ConvertTo-Json -Depth 4
    if ($root) { [IO.File]::WriteAllText((Join-Path $root 'summary.json'),$summary) }
    Write-Output $summary
    if ($hosted -and $env:GITHUB_STEP_SUMMARY) { [IO.File]::AppendAllText($env:GITHUB_STEP_SUMMARY,"``````json`n$summary`n```````n") }
    if (!$hosted -and $root) { Write-Output "Private trial (do not upload): $root" }
}
exit $code

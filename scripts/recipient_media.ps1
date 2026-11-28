# Windows PowerShell 5.1, public anonymous reads only. Dot-sourced by the recipient test.
$repo = 'mud-the-developer/hwp-editor-public'
$web = "https://github.com/$repo"
$api = "https://api.github.com/repos/$repo"
$rc5 = 'v1.0.0-rc.5-build.f83ffb94805d'
function Require($ok) { if (!$ok) { throw 'Release or observation contract mismatch' } }
function Digest($file) {
    $hash=[Security.Cryptography.SHA256]::Create(); $stream=[IO.File]::OpenRead($file)
    try { [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
    finally { $stream.Dispose(); $hash.Dispose() }
}
function Keys($obj, [string[]]$names) {
    $found = @($obj.PSObject.Properties.Name)
    Require ($found.Count -eq $names.Count)
    foreach ($n in $names) { Require ($found -ccontains $n) }
}
function Record($r) {
    Keys $r @('bytes','sha256')
    Require (($r.bytes -is [int] -or $r.bytes -is [long]) -and $r.bytes -gt 0 -and $r.sha256 -cmatch '\A[a-f0-9]{64}\z')
}
function Receive([uri]$url, [string]$file, [long]$limit) {
    # Callers construct the first URL. Never follow a location nominated by JSON.
    for ($i=0; $i -lt 4; $i++) {
        Require ($url.Scheme -ceq 'https' -and $url.IsDefaultPort -and !$url.UserInfo -and !$url.Fragment -and
            (($i -eq 0 -and $url.Host -cin @('api.github.com','github.com','raw.githubusercontent.com')) -or
             ($i -gt 0 -and $url.Host -cin @('release-assets.githubusercontent.com','objects.githubusercontent.com','github-releases.githubusercontent.com'))))
        $req = [Net.HttpWebRequest]::Create($url); $req.AllowAutoRedirect = $false
        $req.UserAgent = 'HWPReview-release-recipient'; $req.Timeout = 30000; $req.ReadWriteTimeout = 30000
        $resp = $req.GetResponse()
        try {
            if ([int]$resp.StatusCode -in @(301,302,303,307,308)) { $url = [uri]::new($url,$resp.Headers['Location']); continue }
            Require ([int]$resp.StatusCode -eq 200 -and $resp.ContentLength -le $limit)
            $src = $resp.GetResponseStream(); $dst = [IO.File]::Open($file,'CreateNew','Write','None')
            try {
                $buf = New-Object byte[] 65536; $timer = [Diagnostics.Stopwatch]::StartNew()
                while (($n = $src.Read($buf,0,$buf.Length)) -gt 0) {
                    Require ($dst.Position + $n -le $limit -and $timer.Elapsed.TotalSeconds -lt 180)
                    $dst.Write($buf,0,$n)
                }
            } finally { $dst.Dispose(); $src.Dispose() }
            return
        } finally { $resp.Dispose() }
    }
    throw 'Unexpected redirect count'
}
function JsonFile($file) { [IO.File]::ReadAllText($file,[Text.UTF8Encoding]::new($false,$true)) | ConvertFrom-Json }
function PublicJson($url,$name) {
    $file = Join-Path $root $name
    Receive $url $file 2MB
    JsonFile $file
}
function Receive-Release([string]$tag) {
    Require ($tag.Length -le 100 -and $tag -cmatch '\Av([0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?)-build\.([a-f0-9]{12})\z')
    $version = $Matches[1]; $prefix = $Matches[2]
    $release = PublicJson "$api/releases/tags/$tag" 'release.json'
    $commit = $release.target_commitish
    Require ($commit -cmatch '\A[a-f0-9]{40}\z' -and $commit.StartsWith($prefix) -and $release.tag_name -ceq $tag -and
        $release.draft -is [bool] -and !$release.draft -and $release.published_at -and $release.html_url -ceq "$web/releases/tag/$tag")
    if ($env:GITHUB_EVENT_NAME -ceq 'release') { Require ($commit -ceq $env:GITHUB_SHA) }
    $ref = PublicJson "$api/git/ref/tags/$tag" 'tag.json'
    Require ($ref.ref -ceq "refs/tags/$tag" -and $ref.object.type -ceq 'commit' -and $ref.object.sha -ceq $commit)
    $compare = PublicJson "$api/compare/$commit...main?per_page=1&page=2" 'ancestry.json'
    Require ($compare.merge_base_commit.sha -ceq $commit -and $compare.status -cin @('identical','ahead'))
    $kitName = "HWPReview-win-x64-$version.zip"
    [string[]]$payloads = @($kitName,"HWPReview-source-$version.zip","HWPReview-corresponding-source-$version.zip",'SOURCE-MATERIALS.txt')
    $manifestName = 'RELEASE-MANIFEST.json'; $sumsName = 'SHA256SUMS.txt'
    [string[]]$names = @($payloads) + @($manifestName,$sumsName)
    $assets = @{}; $base = "$web/releases/download/$tag"
    foreach ($a in $release.assets) {
        $n = $a.name
        Require ($n -cin $names -and !$assets.ContainsKey($n) -and $a.state -ceq 'uploaded' -and $a.browser_download_url -ceq "$base/$n" -and
            $a.size -gt 0 -and $a.digest -cmatch '\Asha256:[0-9a-f]{64}\z')
        $assets[$n] = $a
    }
    Require ($assets.Count -eq $names.Count)
    foreach ($n in @($manifestName,$sumsName,$kitName)) {
        $a = $assets[$n]; $limit = if ($n -ceq $kitName) { 256MB } else { 64KB }
        Require ($a.size -le $limit)
        $file = Join-Path $root $n; Receive "$base/$n" $file $a.size
        Require ((Get-Item -LiteralPath $file).Length -eq $a.size -and "sha256:$(Digest $file)" -ceq $a.digest)
    }
    [array]::Sort($names,[StringComparer]::Ordinal)
    $sums = -join $(foreach ($n in $names) { if ($n -cne $sumsName) { $assets[$n].digest.Substring(7) + '  ' + $n + "`n" } })
    Require ([IO.File]::ReadAllText((Join-Path $root $sumsName)) -ceq $sums)
    $m = JsonFile (Join-Path $root $manifestName)
    Keys $m @('contract','repository','commit','version','executable','assets','qualification')
    Require ($m.contract -ceq 'hwp-public-release-v1' -and $m.repository -ceq $web -and $m.commit -ceq $commit -and $m.version -ceq $version)
    Record $m.executable; Keys $m.assets $payloads
    foreach ($n in $payloads) {
        $r = $m.assets.$n; Record $r
        Require ($r.bytes -eq $assets[$n].size -and "sha256:$($r.sha256)" -ceq $assets[$n].digest)
    }
    $limits = @('other_pc_tested','code_signed','redistribution_ready','hancom_layout_certified')
    Keys $m.qualification ($limits + @('native_evidence_schemas'))
    foreach ($n in $limits) { Require ($m.qualification.$n -is [bool] -and !$m.qualification.$n) }
    Require (($m.qualification.native_evidence_schemas -join ',') -ceq '1,3,4')
    $zipHash = $assets[$kitName].digest.Substring(7)
    if ($tag -ceq $rc5) {
        Require ($commit -ceq 'f83ffb94805dd78ee80bc35ab1139baf3cea9c99' -and $zipHash -ceq '682cc2d742426a14bedfd51e39168e579adc2edf9b29a7da74eb34289a5c0dfd' -and
            $m.executable.sha256 -ceq '3fecb2407f16a6d8e4fb1d31c8076393b746e30d6d4e6448f9647e826dc8c7d1')
    }
    return @{commit=$commit; version=$version; zip=(Join-Path $root $kitName); zipHash=$zipHash; exe=$m.executable; source=$m.assets."HWPReview-source-$version.zip"}
}
function Expand-Received($media,$kit) {
    Add-Type -AssemblyName System.IO.Compression
    $stream = [IO.File]::Open($media.zip,'Open','Read','Read')
    $z=$null
    try {
        Require ((Digest $media.zip) -ceq $media.zipHash)
        # Bound the non-ZIP64 central directory before ZipArchive allocates entries.
        Require ($stream.Length -ge 22)
        $stream.Position=$stream.Length-22; $end=New-Object byte[] 22; Require ($stream.Read($end,0,22) -eq 22)
        $count=[BitConverter]::ToUInt16($end,10); $dirSize=[BitConverter]::ToUInt32($end,12)
        Require ([BitConverter]::ToUInt32($end,0) -eq 0x06054b50 -and [BitConverter]::ToUInt32($end,4) -eq 0 -and
            [BitConverter]::ToUInt16($end,8) -eq $count -and $count -gt 0 -and $count -le 514 -and $dirSize -le 1MB -and
            [BitConverter]::ToUInt32($end,16)+[long]$dirSize+22 -eq $stream.Length -and [BitConverter]::ToUInt16($end,20) -eq 0)
        $stream.Position=0; $buf=New-Object byte[] 65536
        $z = [IO.Compression.ZipArchive]::new($stream,'Read'); $sum = 0L; $seen = @{}
        $source = "HWPReview-source-$($media.version).zip"
        $quick = -join [char[]](0xc0ac,0xc6a9,0xbc95); $quick += '.txt'
        $fixed = @($source,$quick,'HWPReview.exe','BUILD.json','README.txt','AI-INSTALL.md','LICENSE','Install-HWPReview.cmd','Install-HWPReview.ps1','Uninstall-HWPReview.ps1','Setup-Requirements.cmd','INSTALL-MANIFEST.json','SHA256SUMS.txt')
        Require ($z.Entries.Count -eq $count)
        $null = New-Item -ItemType Directory -Path $kit; $null = New-Item -ItemType Directory -Path (Join-Path $kit 'licenses')
        foreach ($e in $z.Entries) {
            $n = $e.FullName; $sum += $e.Length
            Require (($n -cin $fixed -or ($n -cmatch '\Alicenses/[A-Za-z0-9][A-Za-z0-9_.-]{0,180}\z' -and !$n.EndsWith('.') -and
                $e.Name -notmatch '^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)')) -and !$seen.ContainsKey($n) -and $sum -le 384MB -and $e.Length -gt 0 -and $e.Length -le 192MB)
            $seen[$n] = $true; $src = $e.Open(); $dst = [IO.File]::Open((Join-Path $kit $n),'CreateNew','Write','None')
            try {
                while (($read=$src.Read($buf,0,$buf.Length)) -gt 0) { Require ($dst.Position+$read -le $e.Length); $dst.Write($buf,0,$read) }
                Require ($dst.Length -eq $e.Length)
            } finally { $src.Dispose(); $dst.Dispose() }
        }
        foreach ($n in $fixed) { Require $seen.ContainsKey($n) }
        foreach ($pair in @(@('HWPReview.exe',$media.exe),@($source,$media.source))) {
            $file = Join-Path $kit $pair[0]; Require ((Digest $file) -ceq $pair[1].sha256 -and (Get-Item -LiteralPath $file).Length -eq $pair[1].bytes)
        }
    } finally { if ($z) { $z.Dispose() }; $stream.Dispose() }
}

param([string]$Version = '1.25.0')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$target = Join-Path $projectRoot ".tools\databricks-$Version"
New-Item -ItemType Directory -Path $target -Force | Out-Null
$release = Invoke-RestMethod "https://api.github.com/repos/databricks/cli/releases/tags/v$Version"
$archiveName = "databricks_cli_${Version}_windows_amd64.zip"
$archive = $release.assets | Where-Object name -EQ $archiveName
$checksum = $release.assets | Where-Object name -Match '(checksums\.txt|SHA256SUMS)$'
if (@($archive).Count -ne 1 -or @($checksum).Count -ne 1) {
    $release.assets.name | Write-Output
    throw 'Arquivo oficial ou checksum não encontrado na release informada'
}
$zipPath = Join-Path $target $archiveName
$checksumPath = Join-Path $target 'checksums.txt'
Invoke-WebRequest $archive.browser_download_url -OutFile $zipPath
Invoke-WebRequest $checksum.browser_download_url -OutFile $checksumPath
$entry = Get-Content -LiteralPath $checksumPath | Where-Object { $_ -match [regex]::Escape($archiveName) }
if (@($entry).Count -ne 1) { throw 'Checksum ambíguo ou ausente' }
$expected = ($entry -split '\s+')[0].ToLowerInvariant()
$actual = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected) { throw 'SHA-256 do CLI diverge da publicação oficial' }
Expand-Archive -LiteralPath $zipPath -DestinationPath $target -Force
& (Join-Path $target 'databricks.exe') --version

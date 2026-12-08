# adobe-ai-mcp · COM bridge for Adobe Illustrator
# Reads a JSX file, runs it inside Illustrator via COM (late binding),
# writes a JSON envelope to the output file:
#   { ok: true,  wasRunning: bool, retries: int, result: "<DoJavaScript return>" }
#   { ok: false, code: "not_running"|"not_installed"|"launch_timeout"|"com_error"|"error",
#     wasRunning: bool, retries: int, error: "..." }
# ASCII-only on purpose: PowerShell 5.1 reads BOM-less .ps1 as ANSI.
param([string]$JsxPath, [string]$OutPath, [switch]$Launch, [switch]$Persistent)
$ErrorActionPreference = 'Stop'
$script:IllustratorApp = $null

function Write-Result($path, $obj) {
  $json = $obj | ConvertTo-Json -Depth 8 -Compress
  [System.IO.File]::WriteAllText($path, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Invoke-Illustrator($sourcePath, $outputPath, [bool]$mayLaunch) {
  $wasRunning = $true
  try {
    if ($null -eq $script:IllustratorApp) {
      $progId = 'Illustrator.Application'
      $type = [System.Type]::GetTypeFromProgID($progId)
      if ($null -eq $type) {
        Write-Result $outputPath @{ ok = $false; code = 'not_installed'; error = 'Adobe Illustrator is not installed (ProgID not found).' }
        return
      }
      try {
        $script:IllustratorApp = [System.Runtime.InteropServices.Marshal]::GetActiveObject($progId)
      } catch {
        $wasRunning = $false
        if (-not $mayLaunch) {
          Write-Result $outputPath @{ ok = $false; code = 'not_running'; wasRunning = $false; error = 'Illustrator is not running.' }
          return
        }
        $script:IllustratorApp = [System.Activator]::CreateInstance($type)
        $deadline = (Get-Date).AddSeconds(120)
        $ready = $false
        while (-not $ready -and (Get-Date) -lt $deadline) {
          try { $null = $script:IllustratorApp.Documents.Count; $ready = $true } catch { Start-Sleep -Milliseconds 1000 }
        }
        if (-not $ready) {
          $script:IllustratorApp = $null
          Write-Result $outputPath @{ ok = $false; code = 'launch_timeout'; wasRunning = $false; error = 'Illustrator did not become ready within 120 seconds.' }
          return
        }
        Start-Sleep -Seconds 2
      }
    }

    $jsx = [System.IO.File]::ReadAllText($sourcePath, [System.Text.Encoding]::UTF8)
    $r = $script:IllustratorApp.DoJavaScript($jsx)
    Write-Result $outputPath @{ ok = $true; wasRunning = $wasRunning; retries = 0; result = [string]$r }
  } catch {
    $msg = $_.Exception.Message
    $baseException = $_.Exception.GetBaseException()
    $code = 'error'
    # RPC disconnects invalidate the cached reference. Never replay a script
    # that may already have changed the document.
    if ($baseException -is [System.Runtime.InteropServices.COMException]) {
      $code = 'com_error'
      if ($baseException.HResult -in @(-2147417848, -2147023174, -2147418105, -2147417846)) {
        $script:IllustratorApp = $null
      }
    }
    Write-Result $outputPath @{ ok = $false; code = $code; wasRunning = $wasRunning; error = $msg }
  }
}

if (-not $Persistent) {
  if (-not $JsxPath -or -not $OutPath) { throw 'JsxPath and OutPath are required.' }
  Invoke-Illustrator $JsxPath $OutPath $Launch.IsPresent
  exit 0
}

while ($null -ne ($line = [Console]::ReadLine())) {
  try {
    $job = ConvertFrom-Json -InputObject $line
    Invoke-Illustrator $job.source $job.output ([bool]$job.launch)
    [Console]::WriteLine('done')
  } catch {
    [Console]::WriteLine('failed')
  }
}

param([Parameter(Mandatory)][string]$In)
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
Start-Sleep -Milliseconds 800
$mine = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object Id)
if ($mine.Count -ne 1) { Write-Output "ABORT"; exit 3 }
$word.Visible = $false; $word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($In, $false, $false, $false)
    foreach ($p in $doc.Paragraphs) {
        $ls = $p.Range.ListFormat.ListString
        if ($p.Range.ListFormat.ListType -ne 0 -and $ls) {
            $t = ($p.Range.Text -replace "[\r\a]", "").Trim()
            if ($t -match 'step (one|two|three)') { Write-Output ("LIST|{0}|{1}" -f $ls, $t) }
        }
    }
    $doc.Close(0)
}
finally { $word.Quit(0); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) }

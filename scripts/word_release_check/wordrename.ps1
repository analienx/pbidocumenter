param([Parameter(Mandatory)][string]$In, [Parameter(Mandatory)][string]$Out)
# Renames headings and row labels the way people do in Word. SEPARATE Word process, scratch files only.
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
Start-Sleep -Milliseconds 800
$mine = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object Id)
if ($mine.Count -ne 1) {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    Write-Output "ABORT: not a separate Word process"
    exit 3
}
$word.Visible = $false; $word.DisplayAlerts = 0
$doc = $null
try {
    $doc = $word.Documents.Open($In, $false, $false, $false)
    $renames = @(
        @{ k = 'h'; o = '1.1 Purpose';                                  n = '1.1 Why this exists' },
        @{ k = 'h'; o = '1.2 Users and usage';                          n = '1.2 Audience' },
        @{ k = 'h'; o = 'Business scope';                               n = 'What is covered' },
        @{ k = 'h'; o = '1.5 Assumptions, dependencies and limitations'; n = '1.7 Assumptions' },
        @{ k = 'h'; o = '2.2 Connectivity and refresh';                 n = '2.2 Data refresh' },
        @{ k = 'c'; o = 'Document Owner';                               n = 'Owner of this document' },
        @{ k = 'c'; o = 'Refresh schedule';                             n = 'Refresh cadence' },
        @{ k = 'c'; o = 'Technical Owner';                              n = 'Engineer' },
        @{ k = 'c'; o = 'Workspace(s)';                                 n = 'Power BI workspace' },
        @{ k = 'c'; o = 'Document ID';                                  n = 'Doc number' }
    )
    foreach ($e in $renames) {
        if ($e.k -eq 'h') {
            $hit = $null
            foreach ($p in $doc.Paragraphs) {
                if ($p.OutlineLevel -lt 10 -and (($p.Range.Text -replace "[\r\a]", "").Trim()) -eq $e.o) { $hit = $p; break }
            }
            if ($null -eq $hit) { throw "heading not found: $($e.o)" }
            $r = $hit.Range; [void]$r.MoveEnd(1, -1); $r.Text = $e.n
        } else {
            $done = $false
            foreach ($t in $doc.Tables) {
                for ($i = 1; $i -le $t.Rows.Count; $i++) {
                    if ((($t.Cell($i, 1).Range.Text -replace "[\r\a]", "").Trim()) -eq $e.o) { $t.Cell($i, 1).Range.Text = $e.n; $done = $true; break }
                }
                if ($done) { break }
            }
            if (-not $done) { throw "label not found: $($e.o)" }
        }
    }
    $doc.SaveAs2($Out, 16)
    Write-Output ("OK renamed {0}" -f $renames.Count)
}
finally { if ($doc) { $doc.Close(0) }; $word.Quit(0); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) }

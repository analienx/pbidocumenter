param(
    [Parameter(Mandatory)][string]$Action,
    [Parameter(Mandatory)][string]$In,
    [string]$Out,
    [string]$Pdf
)
# Drives a SEPARATE Word process on scratch files only. Never attaches to or quits a user's Word.
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
Start-Sleep -Milliseconds 800
$mine = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object Id)
if ($mine.Count -ne 1) { Write-Output "ABORT: Word did not start its own process (attached to a shared instance); not touching it."; exit 3 }
$word.Visible = $false
$word.DisplayAlerts = 0
$doc = $null
try {
    $doc = $word.Documents.Open($In, $false, $false, $false)
    if ($Action -eq 'export' -or $Pdf) { }
    switch ($Action) {
        'export' { }
        'resave' { }
        'edit_v10' {
            foreach ($t in $doc.Tables) {
                for ($r = 1; $r -le $t.Rows.Count; $r++) {
                    $label = ($t.Cell($r, 1).Range.Text -replace "[\r\a]", "").Trim()
                    if ($label -eq 'CMDB ID') { $t.Cell($r, 2).Range.Text = 'CI0012345' }
                    if ($label -eq 'Document Owner') { $t.Cell($r, 2).Range.Text = 'Jane Owner (edited in Word)' }
                    if ($label -eq 'Refresh schedule') { $t.Cell($r, 2).Range.Text = 'Daily at 06:00 CET' }
                }
            }
            function Set-Para($d, $idx, $text) {
                $d.Paragraphs.Item($idx).Style = 'Normal'
                $r = $d.Paragraphs.Item($idx).Range
                [void]$r.MoveEnd(1, -1)   # keep the paragraph mark, as typing in Word does
                $r.Text = $text
                $r = $d.Paragraphs.Item($idx).Range
                [void]$r.MoveEnd(1, -1)
                $r.Font.Italic = 0; $r.Font.Bold = 0; $r.Font.Color = 0
                return $d.Paragraphs.Item($idx).Range
            }
            for ($i = 1; $i -le $doc.Paragraphs.Count; $i++) {
                $p = $doc.Paragraphs.Item($i)
                $text = ($p.Range.Text -replace "[
]", "").Trim()
                if ($text -eq '1.1 Purpose' -and $p.Style.NameLocal -like 'Heading*') {
                    $one = Set-Para $doc ($i + 1) 'Monitor European retail profitability and spot margin erosion early.'
                    $one.InsertParagraphAfter()
                    $two = Set-Para $doc ($i + 2) 'Used by finance controllers every Monday.'
                    $two.Font.Bold = $true
                    $two.InsertParagraphAfter()
                    $three = Set-Para $doc ($i + 3) 'Runbook'
                    $three.Font.Bold = $false
                    $link = $doc.Range($three.Start, $three.End - 1)
                    [void]$doc.Hyperlinks.Add($link, 'https://example.test/runbook')
                    break
                }
            }
            for ($i = 1; $i -le $doc.Paragraphs.Count; $i++) {
                $p = $doc.Paragraphs.Item($i)
                $text = ($p.Range.Text -replace "[
]", "").Trim()
                if ($text -eq 'Business scope' -and $p.Style.NameLocal -like 'Heading*') {
                    [void](Set-Para $doc ($i + 1) 'European retail only; excludes wholesale.')
                    break
                }
            }
        }
        'delete_review' {
            for ($i = $doc.Paragraphs.Count; $i -ge 1; $i--) {
                $p = $doc.Paragraphs.Item($i)
                if (($p.Range.Text).TrimStart().StartsWith('[REVIEW:')) { $p.Range.Delete() | Out-Null }
            }
        }
        'track_edit' {
            $doc.TrackRevisions = $true
            for ($i = 1; $i -le $doc.Paragraphs.Count; $i++) {
                $p = $doc.Paragraphs.Item($i)
                $text = ($p.Range.Text -replace "[\r\a]", "").Trim()
                if ($text -eq '1.1 Purpose' -and $p.Style.NameLocal -like 'Heading*') {
                    $r = $doc.Paragraphs.Item($i + 1).Range
                    $r.InsertAfter(' (proposed addition)')
                    break
                }
            }
        }
        default { throw "unknown action $Action" }
    }
    if ($Pdf) { $doc.ExportAsFixedFormat($Pdf, 17) }
    if ($Out) { $doc.SaveAs2($Out, 16) }
    Write-Output ("OK {0}: pages={1} revisions={2}" -f $Action, $doc.ComputeStatistics(2), $doc.Revisions.Count)
}
finally {
    if ($doc) { $doc.Close(0) }
    $word.Quit(0)
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}

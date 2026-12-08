param(
    [Parameter(Mandatory)][ValidateSet('export', 'resave', 'delete_review')][string]$Action,
    [Parameter(Mandatory)][string]$In,
    [string]$Out,
    [string]$Pdf
)
# Small Word actions for the release check and for looking at a result by hand:
#   export         open the document and (with -Pdf) write a PDF, to see the layout as Word draws it
#   resave         open and save without any edit (Word rewrites parts of the file; the tool must not call that an edit)
#   delete_review  delete every "[REVIEW: ...]" line, as an owner does once they have checked it
# Runs a SEPARATE Word process on the files you give it. Never attaches to, or quits, a Word you already have open.
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
Start-Sleep -Milliseconds 800
$mine = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object Id)
if ($mine.Count -ne 1) {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    Write-Output "ABORT: Word did not start its own process (attached to a shared instance); not touching it."
    exit 3
}
$word.Visible = $false
$word.DisplayAlerts = 0
$doc = $null
try {
    $doc = $word.Documents.Open($In, $false, $false, $false)
    if ($Action -eq 'delete_review') {
        for ($i = $doc.Paragraphs.Count; $i -ge 1; $i--) {
            $p = $doc.Paragraphs.Item($i)
            if (($p.Range.Text).TrimStart().StartsWith('[REVIEW:')) { [void]$p.Range.Delete() }
        }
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

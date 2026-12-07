param(
    [Parameter(Mandatory)][string]$In,
    [Parameter(Mandatory)][string]$Out,
    [Parameter(Mandatory)][string]$Spec
)
# Fills owner areas in a generated document the way people do in Word. Runs a SEPARATE Word process on scratch files.
$ErrorActionPreference = 'Stop'
$before = @(Get-Process WINWORD -ErrorAction SilentlyContinue | ForEach-Object Id)
$word = New-Object -ComObject Word.Application
Start-Sleep -Milliseconds 800
$mine = @(Get-Process WINWORD -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id } | ForEach-Object Id)
if ($mine.Count -ne 1) {
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
    Write-Output "ABORT: Word did not start its own process; not touching shared Word."
    exit 3
}
$word.Visible = $false
$word.DisplayAlerts = 0
$doc = $null
$u = "caf$([char]0xE9) $([char]0x2013) $([char]0x017E)lu$([char]0x0165)ou$([char]0x010D)k$([char]0xFD)"
$url = 'https://example.test/'

function Clean($rng) { $rng.Font.Bold = 0; $rng.Font.Italic = 0; $rng.Font.Color = -16777216 }
function Set-Text($p, $text, $keep) {
    $r = $p.Range; [void]$r.MoveEnd(1, -1); $r.Text = $text
    $r = $p.Range; [void]$r.MoveEnd(1, -1)
    if (-not $keep) { Clean $r }
    return $r
}
function Add-After($p) {
    $p.Range.InsertParagraphAfter()
    $n = $p.Next(1); $n.Style = -1   # wdStyleNormal (-1): locale-independent; avoids taking the following heading's style
    return $n
}
function Add-Link($d, $p, $word, $href) {
    $r = $p.Range; [void]$r.MoveEnd(1, -1)
    $link = $d.Range($r.End - $word.Length, $r.End)
    [void]$d.Hyperlinks.Add($link, $href)
}

# Fill one container whose first paragraph is $p (a block body paragraph or the first paragraph of a table cell).
function Fill-Para($d, $p, $variant, $token) {
    switch ($variant) {
        'plain'   { [void](Set-Text $p "$token $u" $false) }
        'keepfmt' { [void](Set-Text $p "$token typed over the suggestion" $true) }
        'twopara' {
            [void](Set-Text $p "$token first paragraph" $false)
            $q = Add-After $p
            $r = Set-Text $q "second paragraph, bold" $false
            $r.Font.Bold = 1
        }
        'bullets' {
            [void](Set-Text $p "$token item one" $false)
            $q = Add-After $p; [void](Set-Text $q 'item two' $false)
            $s = Add-After $q; [void](Set-Text $s 'item three' $false)
            foreach ($bp in @($p, $q, $s)) { $bp.Range.ListFormat.ApplyBulletDefault() }
        }
        'numbered' {
            [void](Set-Text $p "$token step one" $false)
            $q = Add-After $p; [void](Set-Text $q 'step two' $false)
            $s = Add-After $q; [void](Set-Text $s 'step three' $false)
            $d.Range($p.Range.Start, $s.Range.End).ListFormat.ApplyNumberDefault()
        }
        'link' {
            [void](Set-Text $p "$token see runbook" $false)
            Add-Link $d $p 'runbook' ($url + ($token -replace '[^a-z0-9]', ''))
        }
        'mixed' {
            [void](Set-Text $p "$token normal italic red bold" $false)
            $r = $p.Range; [void]$r.MoveEnd(1, -1)
            $a = $d.Range($r.End - 14, $r.End - 9); $a.Font.Italic = 1
            $b = $d.Range($r.End - 8, $r.End - 5); $b.Font.Color = 255
            $c = $d.Range($r.End - 4, $r.End); $c.Font.Bold = 1
        }
        'table' {
            [void](Set-Text $p "$token before table" $false)
            $q = Add-After $p
            $t = $d.Tables.Add($q.Range, 2, 2)
            $t.Cell(1, 1).Range.Text = 'Name'; $t.Cell(1, 2).Range.Text = 'Role'
            $t.Cell(2, 1).Range.Text = 'Eva'; $t.Cell(2, 2).Range.Text = 'Steward'
            $t.Borders.Enable = 1
        }
        default { throw "unknown variant $variant" }
    }
}


# Table cells: assign every paragraph in one go (stepping to a "next" paragraph in a cell lands on the row mark).
function Fill-Cell($d, $cell, $variant, $token) {
    $cr = [string][char]13
    $inner = { $r = $cell.Range; [void]$r.MoveEnd(1, -1); return $r }
    switch ($variant) {
        'plain'   { $r = & $inner; $r.Text = "$token $u"; $r = & $inner; Clean $r }
        'keepfmt' { $r = & $inner; $r.Text = "$token typed over the suggestion" }
        'twopara' {
            $r = & $inner; $r.Text = "$token first paragraph" + $cr + 'second paragraph, bold'; $r = & $inner; Clean $r
            $cell.Range.Paragraphs.Item(2).Range.Font.Bold = 1
        }
        'bullets' {
            $r = & $inner; $r.Text = "$token item one" + $cr + 'item two' + $cr + 'item three'; $r = & $inner; Clean $r
            foreach ($bp in $cell.Range.Paragraphs) { $bp.Range.ListFormat.ApplyBulletDefault() }
        }
        'numbered' {
            $r = & $inner; $r.Text = "$token step one" + $cr + 'step two' + $cr + 'step three'; $r = & $inner; Clean $r
            $r = & $inner; $r.ListFormat.ApplyNumberDefault()
        }
        'link' {
            $r = & $inner; $r.Text = "$token see runbook"; $r = & $inner; Clean $r
            $r = & $inner; $link = $d.Range($r.End - 7, $r.End)
            [void]$d.Hyperlinks.Add($link, ($url + ($token -replace '[^a-z0-9]', '')))
        }
        'mixed' {
            $r = & $inner; $r.Text = "$token normal italic red bold"; $r = & $inner; Clean $r
            $r = & $inner
            $d.Range($r.End - 14, $r.End - 9).Font.Italic = 1
            $d.Range($r.End - 8, $r.End - 5).Font.Color = 255
            $d.Range($r.End - 4, $r.End).Font.Bold = 1
        }
        default { throw "unknown cell variant $variant" }
    }
}

try {
    $doc = $word.Documents.Open($In, $false, $false, $false)
    $entries = Get-Content $Spec -Raw | ConvertFrom-Json
    $heads = @{}
    foreach ($p in $doc.Paragraphs) {
        if ($p.OutlineLevel -lt 10) {
            $t = ($p.Range.Text -replace "[\r\a]", "").Trim()
            if (-not $heads.ContainsKey($t)) { $heads[$t] = $p.Range.Start }
        }
    }
    $tabs = @(); for ($i = 1; $i -le $doc.Tables.Count; $i++) { $tabs += [pscustomobject]@{ I = $i; S = $doc.Tables.Item($i).Range.Start } }
    $work = foreach ($e in $entries) {
        $hs = $heads[$e.scope]
        if ($null -eq $hs) { throw "heading not found: $($e.scope)" }
        $ti = 0
        if ($e.kind -eq 'row') { $ti = ($tabs | Where-Object { $_.S -gt $hs } | Select-Object -First 1).I }
        [pscustomobject]@{ E = $e; S = $hs; T = $ti }
    }
    # Bottom-up: edits never move the positions of work still to do.
    foreach ($w in ($work | Sort-Object { $_.S } -Descending)) {
        $e = $w.E; $token = "OWNER[$($e.key)]"
        try {
        if ($e.kind -eq 'row') {
            $tbl = $doc.Tables.Item($w.T); $done = $false
            for ($r = 1; $r -le $tbl.Rows.Count; $r++) {
                if ((($tbl.Cell($r, 1).Range.Text -replace "[\r\a]", "").Trim()) -eq $e.label) {
                    $cell = $tbl.Cell($r, 2)
                    Fill-Cell $doc $cell $e.variant $token
                    $done = $true; break
                }
            }
            if (-not $done) { throw "row not found: $($e.scope) / $($e.label)" }
        } else {
            $h = $doc.Range($w.S, $w.S).Paragraphs.Item(1)
            $first = $h.Next(1)
            $extra = @(); $n = $first.Next(1)
            while ($null -ne $n -and $n.OutlineLevel -ge 10 -and $n.Range.Tables.Count -eq 0 -and $n.Range.Text.StartsWith('[')) { $extra += $n; $n = $n.Next(1) }
            foreach ($x in $extra) { [void]$x.Range.Delete() }
            Fill-Para $doc $first $e.variant $token
        }
            } catch { throw "[$($e.key)/$($e.variant)] $($_.Exception.Message)" }
    }
    $doc.SaveAs2($Out, 16)
    Write-Output ("OK filled {0} areas; pages={1} revisions={2}" -f @($entries).Count, $doc.ComputeStatistics(2), $doc.Revisions.Count)
}
finally {
    if ($doc) { $doc.Close(0) }
    $word.Quit(0)
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}

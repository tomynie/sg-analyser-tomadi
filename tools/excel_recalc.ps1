# Recalculate every .xlsx of a folder in the real Microsoft Excel (COM, read-only)
# and write, next to each workbook, <name>.excel.json with the 'SG Analysis'
# measurement table: column L labels and, for columns M..T, values and displayed text.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File tools\excel_recalc.ps1 <folder>
param([Parameter(Mandatory=$true)][string]$Folder)
$ErrorActionPreference = 'Stop'
$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false; $xl.DisplayAlerts = $false
try {
  foreach ($f in Get-ChildItem $Folder -Filter *.xlsx) {
    $wb = $xl.Workbooks.Open($f.FullName, 0, $true)
    $xl.CalculateFull()
    $ws = $wb.Worksheets.Item('SG Analysis'); $out = @()
    for ($r = 4; $r -le 40; $r++) {
      $l = $ws.Cells.Item($r, 12).Value2
      if ($l) {
        $vals = @(); $texts = @()
        for ($c = 13; $c -le 20; $c++) { $vals += ,$ws.Cells.Item($r, $c).Value2; $texts += ,$ws.Cells.Item($r, $c).Text }
        $out += [pscustomobject]@{ row = $r; label = $l; value = $vals[0]; text = $texts[0]; values = $vals; texts = $texts }
      }
    }
    ConvertTo-Json -InputObject $out -Compress -Depth 4 | Out-File -Encoding utf8 ($f.FullName -replace '\.xlsx$', '.excel.json')
    $wb.Close($false)
  }
  "Excel " + $xl.Version
} finally {
  $xl.Quit(); [void][Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
}

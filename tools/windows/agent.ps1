$ErrorActionPreference='SilentlyContinue'; $ProgressPreference='SilentlyContinue'; $h='http://10.0.2.2:8766'
$w=New-Object Net.WebClient; $w.Encoding=[Text.Encoding]::UTF8
while($true){ $c=$null; try{ $c=$w.DownloadString("$h/next") | ConvertFrom-Json }catch{}
 if($c -and $c.id){ $f="$env:TEMP\j$($c.id).ps1"; [IO.File]::WriteAllText($f, "[Console]::OutputEncoding=[Text.Encoding]::UTF8;`$ProgressPreference='SilentlyContinue'`n"+$c.cmd, (New-Object Text.UTF8Encoding $true))
  $p=New-Object Diagnostics.ProcessStartInfo 'powershell',"-NoProfile -ExecutionPolicy Bypass -File $f"; $p.UseShellExecute=$false; $p.CreateNoWindow=$true; $p.RedirectStandardOutput=$true; $p.RedirectStandardError=$true; $p.StandardOutputEncoding=[Text.Encoding]::UTF8
  $x=[Diagnostics.Process]::Start($p); $e=$x.StandardError.ReadToEndAsync(); $o=$x.StandardOutput.ReadToEndAsync(); [void]$x.WaitForExit([int]$c.wait*1000); if(-not $x.HasExited){$x.Kill()}
  $t=''; if($o.Wait(1500)){$t=$o.Result}; if($e.Wait(500)){$t+=$e.Result}; try{ [void]$w.UploadString("$h/done/$($c.id)", $t) }catch{} }
 else { Start-Sleep -Milliseconds 300 } }

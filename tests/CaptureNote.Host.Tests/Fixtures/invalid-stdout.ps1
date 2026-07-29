$null = [Console]::In.ReadLine()
[Console]::Out.WriteLine("accidental diagnostic output")
[Console]::Out.Flush()
Start-Sleep -Milliseconds 100

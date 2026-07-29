$request = [Console]::In.ReadLine() | ConvertFrom-Json
$event = @{
    version = 1
    request_id = $request.request_id
    type = "result"
    payload = @{ message = "pong" }
}
[Console]::Out.WriteLine(($event | ConvertTo-Json -Compress))
[Console]::Out.Flush()
Start-Sleep -Milliseconds 200

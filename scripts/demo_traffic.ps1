param([ValidateRange(1, 600)][int]$Count = 120)
$ErrorActionPreference = 'Stop'
$body = Get-Content -Raw (Join-Path $PSScriptRoot '../tests/data/example_request.json')
$results = foreach ($i in 1..$Count) {
    $request = @{
        Uri = 'http://127.0.0.1:8000/predict'
        Method = 'Post'
        ContentType = 'application/json'
        Headers = @{'X-Experiment-ID' = "demo-$i"}
        Body = $body
        TimeoutSec = 5
    }
    (Invoke-RestMethod @request).variant
    Start-Sleep -Milliseconds 250
}
$results | Group-Object | Select-Object Name, Count

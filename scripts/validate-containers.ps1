$dockerApplication = Get-Command docker -ErrorAction SilentlyContinue
$dockerExecutable = if ($dockerApplication) {
    $dockerApplication.Source
} elseif (Test-Path -LiteralPath "C:\Program Files\Docker\Docker\resources\bin\docker.exe") {
    "C:\Program Files\Docker\Docker\resources\bin\docker.exe"
} else {
    $null
}
if (-not $dockerExecutable) {
    throw "Docker is required to validate compose.yaml"
}

$validationValues = @{
    "OPSPILOT_DATABASE_URL" = "postgresql+psycopg://opspilot:compose-validation@db:5432/opspilot"
    "POSTGRES_PASSWORD" = "compose-validation"
}
$previousValues = @{}

try {
    foreach ($name in $validationValues.Keys) {
        $previousValues[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
        if (-not $previousValues[$name]) {
            [Environment]::SetEnvironmentVariable(
                $name,
                $validationValues[$name],
                "Process"
            )
        }
    }

    & $dockerExecutable compose --file compose.yaml config --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose configuration validation failed"
    }

    Write-Host "compose.yaml is valid"
}
finally {
    foreach ($name in $previousValues.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousValues[$name], "Process")
    }
}

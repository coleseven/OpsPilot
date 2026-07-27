param(
    [ValidatePattern("^https?://")]
    [string]$BaseUri = "http://localhost:8000",

    [switch]$AllowStateChanges
)

Set-StrictMode -Version Latest

$serviceUri = $BaseUri.TrimEnd("/")
$demoTicketId = "20000000-0000-4000-8000-000000000001"

function Invoke-OpsPilotRequest {
    param(
        [Parameter(Mandatory)]
        [ValidateSet("GET", "POST")]
        [string]$Method,

        [Parameter(Mandatory)]
        [string]$Path,

        [hashtable]$Headers = @{},

        [switch]$EmptyJsonBody
    )

    $request = @{
        Method      = $Method
        Uri         = "$serviceUri$Path"
        Headers     = $Headers
        ErrorAction = "Stop"
    }
    if ($EmptyJsonBody) {
        $request.ContentType = "application/json"
        $request.Body = "{}"
    }
    Invoke-RestMethod @request
}

Write-Host "OpsPilot deterministic demo"
Write-Host "API: $serviceUri"

$live = Invoke-OpsPilotRequest -Method GET -Path "/health/live"
$ready = Invoke-OpsPilotRequest -Method GET -Path "/health/ready"
$state = Invoke-OpsPilotRequest -Method GET -Path "/api/simulator/state"
$assets = Invoke-OpsPilotRequest -Method GET -Path "/api/simulator/assets"

Write-Host "Liveness: $($live.status)"
Write-Host "Readiness: $($ready.status)"
Write-Host "Simulator revision: $($state.state_revision); active fault: $($state.active_fault)"
Write-Host "Synthetic assets:"
$assets | Select-Object hostname, asset_type, ip_address | Format-Table -AutoSize

if (-not $AllowStateChanges) {
    Write-Host "Read-only preview complete. No simulator state was changed."
    Write-Host "Use -AllowStateChanges only for the explicit approval-gated local walkthrough."
    exit 0
}

$adminToken = $env:OPSPILOT_ADMIN_TOKEN
$approverToken = $env:OPSPILOT_APPROVER_TOKEN
if ([string]::IsNullOrWhiteSpace($adminToken) -or
    [string]::IsNullOrWhiteSpace($approverToken)) {
    throw "State-changing demo requires OPSPILOT_ADMIN_TOKEN and OPSPILOT_APPROVER_TOKEN."
}

$adminHeaders = @{ "X-Admin-Token" = $adminToken }
$approverHeaders = @{ Authorization = "Bearer $approverToken" }

Write-Host "Resetting only the deterministic simulator and injecting stale_dns_record..."
Invoke-OpsPilotRequest -Method POST -Path "/api/simulator/reset" -Headers $adminHeaders |
    Out-Null
Invoke-OpsPilotRequest `
    -Method POST `
    -Path "/api/simulator/faults/stale_dns_record" `
    -Headers $adminHeaders |
    Out-Null

$prepared = Invoke-OpsPilotRequest `
    -Method POST `
    -Path "/api/workflows/stale-dns/$demoTicketId/prepare" `
    -EmptyJsonBody

if ([string]::IsNullOrWhiteSpace([string]$prepared.approval_id)) {
    throw "Workflow did not return a pending approval identifier."
}

Write-Host "Workflow status: $($prepared.status)"
Write-Host "Diagnosis: $($prepared.diagnosis.root_cause)"
Write-Host "Proposed action: $($prepared.remediation_plan.action)"
Write-Host "Proposed tool: $($prepared.remediation_plan.tool_name)"
Write-Host "Target asset: $($prepared.remediation_plan.target_asset_id)"
Write-Host "Rollback: $($prepared.remediation_plan.rollback_plan)"

$expectedConfirmation = "APPROVE $($prepared.approval_id)"
$operatorConfirmation = Read-Host "Type '$expectedConfirmation' to authorize this exact action"
if ($operatorConfirmation -cne $expectedConfirmation) {
    Write-Host "Approval was not granted. Remediation was not executed."
    exit 0
}

$approved = Invoke-OpsPilotRequest `
    -Method POST `
    -Path "/api/approvals/$($prepared.approval_id)/approve" `
    -Headers $approverHeaders `
    -EmptyJsonBody
Write-Host "Approval status: $($approved.status)"

$completed = Invoke-OpsPilotRequest `
    -Method POST `
    -Path "/api/workflows/stale-dns/$demoTicketId/complete" `
    -EmptyJsonBody
$audit = Invoke-OpsPilotRequest `
    -Method GET `
    -Path "/api/workflows/stale-dns/$demoTicketId/audit"
$report = Invoke-OpsPilotRequest `
    -Method GET `
    -Path "/api/workflows/$demoTicketId/report"

Write-Host "Final workflow status: $($completed.status)"
Write-Host "Fresh verification:"
$completed.verification | ConvertTo-Json -Depth 8
Write-Host "Audit counts: evidence=$($audit.evidence.Count), transitions=$($audit.transitions.Count), tool_calls=$($audit.tool_calls.Count)"
Write-Host "Final report: disposition=$($report.outcome.disposition), operation=$($report.operation_claim.operation.outcome)"
Write-Host "Report references: workflow_revision=$($report.audit_references.workflow_revision), operation_id=$($report.audit_references.remediation_operation_id)"

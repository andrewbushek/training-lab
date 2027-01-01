[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('GARMIN_PERSONAL_API_KEY', 'ANTHROPIC_API_KEY')]
    [string]$SecretId,
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[a-z][a-z0-9-]{4,28}[a-z0-9]$')]
    [string]$ProjectId,
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$')]
    [string]$PersonalAccount,
    [switch]$Gui
)

# Run interactively only after the owner approves adding this secret version.
# The secret container must already exist in the explicitly approved project.
# Never paste a credential into the command line or a chat message.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$gcloudCommand = (Get-Command gcloud.cmd -ErrorAction Stop).Source
$sdkRoot = Split-Path -Parent (Split-Path -Parent $gcloudCommand)
$sdkPython = Join-Path $sdkRoot 'platform\bundledpython\python.exe'
$gcloudScript = Join-Path $sdkRoot 'lib\gcloud.py'
if (!(Test-Path -LiteralPath $sdkPython) -or !(Test-Path -LiteralPath $gcloudScript)) {
    throw 'The Google Cloud SDK bundled Python was not found. No secret was requested.'
}

$secretInput = $null
$plain = $null
$secretBytes = $null
$pointer = [IntPtr]::Zero
$process = $null
try {
    Write-Host "Target: $projectId / $SecretId"
    Write-Host 'Input is masked. Paste the existing credential from your vault; it will not be printed or saved locally.'
    if ($Gui) {
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        $dialog = [Windows.Forms.Form]::new()
        $dialog.Text = 'Training Lab - secure secret import'
        $dialog.ClientSize = [Drawing.Size]::new(580, 190)
        $dialog.StartPosition = 'CenterScreen'
        $dialog.FormBorderStyle = 'FixedDialog'
        $dialog.MaximizeBox = $false
        $dialog.MinimizeBox = $false
        $label = [Windows.Forms.Label]::new()
        $label.Text = "Paste your Garmin Personal API key.`nTarget: $projectId / $SecretId`nThe value goes directly to Google Secret Manager and is never printed."
        if ($SecretId -eq 'ANTHROPIC_API_KEY') {
            $label.Text = "Paste your Anthropic API key.`nTarget: $projectId / $SecretId`nThe value goes directly to Google Secret Manager and is never printed."
        }
        $label.Location = [Drawing.Point]::new(16, 14)
        $label.Size = [Drawing.Size]::new(550, 65)
        $entry = [Windows.Forms.TextBox]::new()
        $entry.Location = [Drawing.Point]::new(16, 88)
        $entry.Size = [Drawing.Size]::new(548, 26)
        $entry.UseSystemPasswordChar = $true
        $storeButton = [Windows.Forms.Button]::new()
        $storeButton.Text = 'Store securely'
        $storeButton.Location = [Drawing.Point]::new(316, 137)
        $storeButton.Size = [Drawing.Size]::new(130, 32)
        $storeButton.DialogResult = [Windows.Forms.DialogResult]::OK
        $cancelButton = [Windows.Forms.Button]::new()
        $cancelButton.Text = 'Cancel'
        $cancelButton.Location = [Drawing.Point]::new(456, 137)
        $cancelButton.Size = [Drawing.Size]::new(108, 32)
        $cancelButton.DialogResult = [Windows.Forms.DialogResult]::Cancel
        $dialog.Controls.AddRange(@($label, $entry, $storeButton, $cancelButton))
        $dialog.AcceptButton = $storeButton
        $dialog.CancelButton = $cancelButton
        try {
            if ($dialog.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) {
                throw 'Secret import cancelled. Nothing was uploaded.'
            }
            $secretInput = ConvertTo-SecureString -String $entry.Text -AsPlainText -Force
            $entry.Clear()
        } finally {
            $entry.Clear()
            $dialog.Dispose()
        }
    } else {
        $secretInput = Read-Host 'Credential' -AsSecureString
    }
    if ($secretInput.Length -lt 16 -or $secretInput.Length -gt 8192) {
        throw 'Credential length is invalid. Nothing was uploaded.'
    }
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secretInput)
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    if ($plain -ne $plain.Trim() -or $plain.Contains("`r") -or $plain.Contains("`n")) {
        throw 'Credential contains surrounding whitespace or line breaks. Nothing was uploaded.'
    }
    if ($SecretId -eq 'ANTHROPIC_API_KEY' -and !$plain.StartsWith('sk-ant-api')) {
        throw 'Expected an Anthropic API key. Nothing was uploaded.'
    }
    $secretBytes = [Text.UTF8Encoding]::new($false).GetBytes($plain)
    $plain = $null
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    $pointer = [IntPtr]::Zero

    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $sdkPython
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in @($gcloudScript, 'secrets', 'versions', 'add', $SecretId,
        '--data-file=-', "--project=$projectId", "--account=$personalAccount",
        '--quiet', '--verbosity=error', '--format=value(name)')) {
        [void]$start.ArgumentList.Add($argument)
    }
    $start.Environment['CLOUDSDK_CORE_DISABLE_FILE_LOGGING'] = 'true'
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $start
    if (!$process.Start()) { throw 'Secret upload did not start.' }
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    $process.StandardInput.BaseStream.Write($secretBytes, 0, $secretBytes.Length)
    $process.StandardInput.Close()
    [Array]::Clear($secretBytes, 0, $secretBytes.Length)
    $secretBytes = $null
    if (!$process.WaitForExit(60000)) {
        $process.Kill($true)
        throw 'Upload timed out. Check version metadata before retrying; it may have completed.'
    }
    # Do not echo either subprocess stream: service diagnostics must not disclose input.
    [void]$stdout.GetAwaiter().GetResult()
    [void]$stderr.GetAwaiter().GetResult()
    if ($process.ExitCode -ne 0) {
        throw 'Upload failed. Verify personal login, the secret container and permissions before retrying.'
    }
    Write-Host 'A new secret version was stored successfully. Its value was not displayed.'
} finally {
    if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    if ($secretBytes) { [Array]::Clear($secretBytes, 0, $secretBytes.Length) }
    if ($secretInput) { $secretInput.Dispose() }
    if ($process) { $process.Dispose() }
    $plain = $null
    $secretInput = $null
    $secretBytes = $null
}

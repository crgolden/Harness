param([Parameter(Mandatory)][string]$Words)
Set-StrictMode -Version Latest
$ErrorActionPreference = [Management.Automation.ActionPreference]::Stop

$key = [Security.Cryptography.RSA]::Create()
$value = $key.SignData([Text.Encoding]::UTF8.GetBytes($Words), [Security.Cryptography.HashAlgorithmName]::SHA256, [Security.Cryptography.RSASignaturePadding]::Pss)
[ordered]@{
    modulus = [Convert]::ToBase64String($key.ExportParameters($false).Modulus)
    value   = [Convert]::ToBase64String($value)
} | ConvertTo-Json
$key.Dispose()

#Requires -Version 7.2
# Windows-only. Opens an enrolled user key silently. No key creation or export.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Digest,
    [Parameter(Mandatory)][ValidatePattern('^04[0-9a-f]{128}$')][string]$PublicPoint
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not $IsWindows) { throw 'Windows required' }
if ((Get-CimInstance -ClassName Win32_ComputerSystem).Manufacturer -notmatch '^LENOVO') {
    throw 'Unexpected device manufacturer'
}
$tpm = Get-Tpm
if (-not ($tpm.TpmPresent -and $tpm.TpmReady -and $tpm.TpmEnabled) -or $tpm.LockedOut) {
    throw 'TPM unavailable'
}
$name = $env:ETS_WITNESS_KEY_NAME
if ([string]::IsNullOrWhiteSpace($name)) { throw 'Missing enrolled signing key name' }
$provider = [System.Security.Cryptography.CngProvider]::new('Microsoft Platform Crypto Provider')
$key = [System.Security.Cryptography.CngKey]::Open(
    $name, $provider, [System.Security.Cryptography.CngKeyOpenOptions]::Silent
)
try {
    if ($key.Provider.Provider -ne $provider.Provider -or
        $key.Algorithm.Algorithm -ne 'ECDSA_P256' -or
        $key.KeySize -ne 256 -or $key.IsEphemeral -or
        $key.ExportPolicy -ne [System.Security.Cryptography.CngExportPolicies]::None -or
        $key.KeyUsage -ne [System.Security.Cryptography.CngKeyUsages]::Signing) {
        throw 'Signing key policy mismatch'
    }
    $signer = [System.Security.Cryptography.ECDsaCng]::new($key)
    try {
        $public = $signer.ExportParameters($false)
        $point = '04' + [Convert]::ToHexString($public.Q.X) + [Convert]::ToHexString($public.Q.Y)
        if ($point -ne $PublicPoint) { throw 'Unexpected enrollment' }
        $signature = $signer.SignHash(
            [Convert]::FromHexString($Digest),
            [System.Security.Cryptography.DSASignatureFormat]::Rfc3279DerSequence
        )
        [Console]::WriteLine([Convert]::ToHexString($signature))
    } finally { $signer.Dispose() }
} finally { $key.Dispose() }

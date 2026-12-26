param([Parameter(Mandatory)][string] $OutputDirectory)
$ErrorActionPreference = 'Stop'
$rsa = [Security.Cryptography.RSA]::Create(2048)
try {
    $request = [Security.Cryptography.X509Certificates.CertificateRequest]::new(
        'CN=localhost', $rsa, [Security.Cryptography.HashAlgorithmName]::SHA256,
        [Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $names = [Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
    $names.AddDnsName('localhost')
    $names.AddIpAddress([Net.IPAddress]::Loopback)
    $request.CertificateExtensions.Add($names.Build())
    $certificate = $request.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-5), [DateTimeOffset]::UtcNow.AddHours(2))
    try {
        [IO.File]::WriteAllText((Join-Path $OutputDirectory 'tls-cert.pem'), $certificate.ExportCertificatePem())
        [IO.File]::WriteAllText((Join-Path $OutputDirectory 'tls-key.pem'), $rsa.ExportPkcs8PrivateKeyPem())
    } finally {
        $certificate.Dispose()
    }
} finally {
    $rsa.Dispose()
}

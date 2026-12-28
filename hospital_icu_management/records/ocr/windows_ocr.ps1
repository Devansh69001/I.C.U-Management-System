# Local OCR using the OCR engine built into Windows 10/11 (Windows.Media.Ocr) and the built-in PDF
# renderer (Windows.Data.Pdf). No third-party software or network access is used.
#
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File windows_ocr.ps1 -Path <file> [-MaxPages 5]
# Output (stdout, UTF-8 JSON): {"ok":true,"engine":"windows.media.ocr","language":"en-US","pages":[{"page":1,"text":"..."}]}
param(
    [Parameter(Mandatory = $true)][string]$Path,
    [int]$MaxPages = 5
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

function Emit($obj) { $obj | ConvertTo-Json -Depth 5 -Compress | Write-Output }

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
    $null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]

    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    function Await($op, [Type]$resultType) {
        $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
        $null = $task.Wait(60000)
        return $task.Result
    }
    $asTaskAction = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
    function AwaitAction($op) { $null = $asTaskAction.Invoke($null, @($op)).Wait(60000) }

    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) {
        $lang = New-Object Windows.Globalization.Language 'en-US'
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    }
    if ($null -eq $engine) { Emit @{ ok = $false; error = 'No Windows OCR language pack is installed.' }; exit 0 }

    $full = (Resolve-Path -LiteralPath $Path).Path
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($full)) ([Windows.Storage.StorageFile])

    function OcrStream($stream) {
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @($result.Lines | ForEach-Object { $_.Text })
        return ($lines -join "`n")
    }

    $pages = @()
    if ($full.ToLower().EndsWith('.pdf')) {
        $pdf = Await ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
        $count = [Math]::Min([int]$pdf.PageCount, $MaxPages)
        for ($i = 0; $i -lt $count; $i++) {
            $page = $pdf.GetPage([uint32]$i)
            $mem = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
            $opts = New-Object Windows.Data.Pdf.PdfPageRenderOptions
            # render at ~2x for better recognition (capped by OcrEngine.MaxImageDimension)
            $w = [Math]::Min([double]$page.Size.Width * 2, [double][Windows.Media.Ocr.OcrEngine]::MaxImageDimension)
            $opts.DestinationWidth = [uint32]$w
            AwaitAction ($page.RenderToStreamAsync($mem, $opts))
            $pages += @{ page = $i + 1; text = (OcrStream $mem) }
            $page.Dispose()
        }
        Emit @{ ok = $true; engine = 'windows.media.ocr'; language = $engine.RecognizerLanguage.LanguageTag; pages = $pages; page_count = [int]$pdf.PageCount }
    }
    else {
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $pages += @{ page = 1; text = (OcrStream $stream) }
        Emit @{ ok = $true; engine = 'windows.media.ocr'; language = $engine.RecognizerLanguage.LanguageTag; pages = $pages; page_count = 1 }
    }
}
catch {
    Emit @{ ok = $false; error = ($_.Exception.Message) }
}

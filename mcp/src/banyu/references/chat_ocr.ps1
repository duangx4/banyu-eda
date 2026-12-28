# Windows built-in OCR. Receive only bounded encoded image bytes, never a filename.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-Operation($op, [type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.GetAwaiter().GetResult()
}
$language = [Windows.Globalization.Language]::new('zh-Hans-CN')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
if (!$engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (!$engine) { throw 'No Windows OCR language' }
$english = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
$images = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$results = foreach ($data in $images) {
    $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    $writer = [Windows.Storage.Streams.DataWriter]::new($stream)
    $bitmap = $null
    try {
        $writer.WriteBytes([Convert]::FromBase64String($data))
        $null = Wait-Operation $writer.StoreAsync() ([uint32])
        $stream.Seek(0)
        $decoder = Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        if ([Math]::Max($decoder.PixelWidth,$decoder.PixelHeight) -gt 4096) { throw 'Oversize' }
        $bitmap = Wait-Operation $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Wait-Operation $engine.RecognizeAsync($bitmap) ([Windows.Media.Ocr.OcrResult])
        $page = @{ lines = @($result.Lines | ForEach-Object { $_.Text }) }
        if ($english -and $engine.RecognizerLanguage.LanguageTag -ne $english.RecognizerLanguage.LanguageTag) {
            $other = Wait-Operation $english.RecognizeAsync($bitmap) ([Windows.Media.Ocr.OcrResult])
            $page.english = @($other.Lines | ForEach-Object { $_.Text })
        }
        $page
    } finally {
        if ($bitmap) { $bitmap.Dispose() }
        $writer.Dispose()
        $stream.Dispose()
    }
}
ConvertTo-Json -InputObject @($results) -Compress -Depth 4

<#
.SYNOPSIS
    歯科AIラボ（@zero_admin_dr）第2回本編動画 最終ドラフト結合スクリプト
.DESCRIPTION
    OBS録画映像 (raw_screen.mp4)、VOICEVOX音声 (ep2_voice_full.wav)、
    SRT字幕 (ep2_subtitles.srt) を FFmpeg で結合し、
    Windows「コントロールされたフォルダーアクセス」対策のため
    %USERPROFILE%\Downloads\ep2_staging 経由で C:\zero_admin_dr\youtube\ep02\output\ep2_final_draft.mp4 を出力します。
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File C:\zero_admin_dr\youtube\ep02\mux_ep2_video.ps1
#>

[CmdletBinding()]
param(
    [string]$VideoPath    = (Join-Path $PSScriptRoot "raw_screen.mp4"),
    [string]$AudioPath    = (Join-Path $PSScriptRoot "output\ep2_voice_full.wav"),
    [string]$SubtitlePath = (Join-Path $PSScriptRoot "output\ep2_subtitles.srt"),
    [string]$OutputPath   = (Join-Path $PSScriptRoot "output\ep2_final_draft.mp4"),
    [string]$StagingDir   = (Join-Path $env:USERPROFILE "Downloads\ep2_staging"),
    [string]$FontName     = "Meiryo",
    [int]$FontSize        = 22,
    [int]$MarginV         = 35,
    [switch]$KeepStaging
)

$ErrorActionPreference = "Stop"

# 1. ffmpeg 存在確認
$ffmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ffmpegCmd) {
    Write-Error "ffmpeg が見つかりません。PATH に ffmpeg を追加してから再実行してください。"
    exit 1
}

# 2. 入力ファイル確認
$requiredFiles = @(
    @{ Label = "録画映像 (raw_screen.mp4)"; Path = $VideoPath },
    @{ Label = "音声ファイル (ep2_voice_full.wav)"; Path = $AudioPath },
    @{ Label = "字幕ファイル (ep2_subtitles.srt)"; Path = $SubtitlePath }
)
foreach ($item in $requiredFiles) {
    if (-not (Test-Path -LiteralPath $item.Path)) {
        Write-Error "$($item.Label) が見つかりません: $($item.Path)"
        exit 1
    }
}

# 3. ステージング・出力ディレクトリ作成
if (-not (Test-Path -LiteralPath $StagingDir)) {
    New-Item -ItemType Directory -Path $StagingDir -Force | Out-Null
}
$outputDir = Split-Path -Parent $OutputPath
if (-not (Test-Path -LiteralPath $outputDir)) {
    New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
}

# 4. 長さ情報（ffprobe があれば参考表示）
$ffprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue
if ($ffprobeCmd) {
    $vDur = (& ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 $VideoPath).Trim()
    $aDur = (& ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 $AudioPath).Trim()
    Write-Host "[INFO] 映像長: ${vDur}s / 音声長: ${aDur}s"
}

# 5. SRT をステージングへコピー（Windowsパス・ドライブレターのエスケープ問題を回避）
$stagedSrtName = "ep2_subtitles_mux.srt"
$stagedSrtPath = Join-Path $StagingDir $stagedSrtName
$stagedOutPath = Join-Path $StagingDir "ep2_final_draft.mp4"

Copy-Item -LiteralPath $SubtitlePath -Destination $stagedSrtPath -Force
if (Test-Path -LiteralPath $stagedOutPath) {
    Remove-Item -LiteralPath $stagedOutPath -Force
}

$forceStyle = "FontName=$FontName,FontSize=$FontSize,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,MarginV=$MarginV"
$vfArg = "subtitles=${stagedSrtName}:force_style='$forceStyle'"

Write-Host "[INFO] FFmpeg 結合開始（ステージング出力: $stagedOutPath）..."

Push-Location -LiteralPath $StagingDir
try {
    & ffmpeg -y `
        -i $VideoPath `
        -i $AudioPath `
        -vf $vfArg `
        -map "0:v:0" `
        -map "1:a:0" `
        -c:v libx264 `
        -preset fast `
        -crf 18 `
        -pix_fmt yuv420p `
        -c:a aac `
        -b:a 192k `
        -movflags +faststart `
        -shortest `
        $stagedOutPath

    if ($LASTEXITCODE -ne 0) {
        throw "ffmpeg が終了コード $LASTEXITCODE で失敗しました。"
    }
}
finally {
    Pop-Location
}

# 6. Move-Item で最終出力先へ移動（Controlled Folder Access 対策）
Move-Item -LiteralPath $stagedOutPath -Destination $OutputPath -Force

if (-not $KeepStaging) {
    if (Test-Path -LiteralPath $stagedSrtPath) {
        Remove-Item -LiteralPath $stagedSrtPath -Force
    }
}

$outInfo = Get-Item -LiteralPath $OutputPath
Write-Host "===================================================================="
Write-Host "[DONE] 最終ドラフト動画の出力が完了しました"
Write-Host ("  出力パス : {0}" -f $outInfo.FullName)
Write-Host ("  サイズ   : {0:N0} bytes ({1:N2} MB)" -f $outInfo.Length, ($outInfo.Length / 1MB))
Write-Host "===================================================================="

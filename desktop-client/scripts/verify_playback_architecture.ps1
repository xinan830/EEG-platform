$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$coordinator = Get-Content (Join-Path $repoRoot 'desktop-client\BrainPlatform.Desktop\Shared\Time\RecordingPlaybackTimeCoordinator.cs') -Raw
$catalogPlayback = Get-Content (Join-Path $repoRoot 'desktop-client\BrainPlatform.Desktop\Modules\Algorithms\ViewModels\Catalog\AlgorithmListViewModel.OnDemand.cs') -Raw

if ($catalogPlayback -match 'cursor\s*[+\-]=|DynamicPreviewCursorSeconds\s*[+\-]=') {
    throw 'Algorithm preview code must not advance the playback cursor itself.'
}
foreach ($member in 'CursorSample', 'Generation', 'RecordingId', 'PlaybackRate') {
    if ($coordinator -notmatch "\b$member\b") {
        throw "Playback coordinator is missing required cursor member: $member"
    }
}

Write-Output 'Playback architecture boundary checks passed.'

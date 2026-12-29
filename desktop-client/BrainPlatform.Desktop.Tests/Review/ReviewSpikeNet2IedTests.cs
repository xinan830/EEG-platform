using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Controls;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class ReviewSpikeNet2IedTests
{
    [Fact]
    public async Task IndependentEndToEndFlow_CompletesWithZeroExtensionCalls()
    {
        var client = new FakeSpikeNet2Client { DelayNextRun = true };
        var vm = new SpikeNet2ReviewViewModel { PollInterval = TimeSpan.FromMilliseconds(10) };
        vm.SourceRequested += (_, _) => client.SourceExtensionCalls++;
        double? soughtTime = null;
        vm.SeekToTimeRequested = s => soughtTime = s;

        await vm.LoadRecordingAsync(client, "rec-independent");
        Assert.True(vm.IsEligible);
        Assert.Equal(0, client.StartRunCalls); // Opening panel never auto-scans.

        // Cursor changes / playback never trigger scanning or API calls.
        vm.SetCursorSeconds(12.5);
        vm.SetCursorSeconds(35.0);
        Assert.Equal(0, client.StartRunCalls);

        // Start scan & wait for poll completion.
        vm.ScanStartSecondsText = "invalid";
        await vm.StartScanAsync();
        Assert.True(vm.HasError);
        vm.ScanStartSecondsText = "0";
        await vm.StartScanAsync();
        var deadline = DateTime.UtcNow.AddSeconds(5);
        while (vm.IsScanning && DateTime.UtcNow < deadline) await Task.Delay(15);

        Assert.False(vm.IsScanning);
        Assert.Equal("completed", vm.CurrentRun?.Status);
        Assert.Equal(2, vm.TotalCandidatesCount);
        Assert.Equal(4, vm.WindowScores.Count);

        // Select candidate -> jumps waveform to representative window center.
        vm.SelectedCandidate = vm.Candidates[0];
        Assert.Equal(10.75, soughtTime);
        Assert.Contains("最高分窗中心", vm.SelectedCandidateSummaryText);

        // Confirm with note, then reload recording to verify recovery.
        vm.NoteDraft = "typical spike-wave";
        await vm.SaveReviewAsync("confirmed");
        Assert.Equal(1, vm.ConfirmedCount);
        Assert.Contains("0.50", vm.ConfirmedDensityText);

        await vm.WriteSelectedMarkerAsync();
        await vm.WriteSelectedMarkerAsync();
        Assert.Contains("已去重", vm.LastActionMessage);

        // Display threshold filter preserves total_candidates.
        Assert.Equal(0, vm.DisplayMinScore);
        vm.DisplayMinScore = 0.85;
        await vm.ApplyDisplayFilterAsync();
        Assert.Equal(2, vm.TotalCandidatesCount);
        Assert.Equal(1, vm.FilteredCandidatesCount);

        // Rebuild creates new version without starting new run.
        var runsBefore = client.StartRunCalls;
        vm.SelectedStatusFilterOption = vm.StatusFilterOptions[2];
        vm.RebuildThresholdText = "0.10";
        vm.SelectWindowScoresTabCommand.Execute(null);
        await vm.RebuildCandidatesAsync();
        Assert.Equal(0.10, vm.GenerationThreshold);
        Assert.Equal(0, vm.DisplayMinScore);
        Assert.Equal("all", vm.ReviewStatusFilter);
        Assert.True(vm.IsCandidatesTabActive);
        Assert.Equal(0.1085, Assert.Single(vm.Candidates).PeakScore);
        Assert.Equal(runsBefore, client.StartRunCalls);
        Assert.Equal(1, client.RebuildCalls);

        // Reload recording recovers completed run without starting a new scan.
        await vm.LoadRecordingAsync(client, "rec-independent");
        Assert.Equal(runsBefore, client.StartRunCalls);

        // De-identified exports default to excluding free notes.
        var json = await vm.ExportJsonAsync();
        var csv = await vm.ExportCsvAsync();
        Assert.NotNull(json);
        Assert.NotNull(csv);
        Assert.DoesNotContain("typical spike-wave", json);
        Assert.Contains("include_free_notes,false", csv);

        // Zero calls to Sleep Staging or 3D Source Localization extensions.
        Assert.Equal(0, client.SleepExtensionCalls);
        Assert.Equal(0, client.SourceExtensionCalls);
        vm.SelectedCandidate = vm.Candidates[0];
        (double, double) bounds = default;
        vm.SourceRequested += (s, e) => bounds = (s, e);
        vm.SourceCommand.Execute(null);
        Assert.Equal(10, bounds.Item2 - bounds.Item1, 6);
        Assert.InRange(vm.SelectedCandidate.RepresentativeTimeSeconds, bounds.Item1, bounds.Item2);
        Assert.Equal(1, client.SourceExtensionCalls);
        Assert.Equal(0, client.SleepExtensionCalls);
    }

    [Fact]
    public void PanelIsRegisteredAsStandaloneFullRunLookup()
    {
        var policy = ReviewPanelCursorPolicy.ResolveExecutionMode(RecordingReviewViewModel.SpikeNet2IedPanelId, false);
        Assert.Equal(ReviewPanelExecutionMode.FullRunLookup, policy);
        Assert.True(ReviewPanelCursorPolicy.IsStandalone(RecordingReviewViewModel.SpikeNet2IedPanelId));
    }

    [Fact]
    public void SwitchingRecordingIsolatesState()
    {
        var client = new FakeSpikeNet2Client();
        var vm = new SpikeNet2ReviewViewModel();
        vm.UpdateViewerContrast("AVG", "1–40 Hz", true);
        Assert.Contains("不影响 SpikeNet2", vm.ViewerContrastText);
        vm.Clear("已切换");
        Assert.Empty(vm.Candidates);
        Assert.Equal(0, vm.TotalCandidatesCount);
        Assert.Null(vm.CurrentRun);
        Assert.Equal(0, client.StartRunCalls);
    }

    [Fact]
    public void ScoreChartControl_HandlesNarrowWidthWithoutThrowing()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var ctrl = new SpikeNet2ScoreChartControl
                {
                    Scores =
                    [
                        new(0, 0.0, 1.0, 0, 250, 0.15, true, null, 0),
                        new(1, 1.0, 2.0, 250, 500, null, false, "gap_or_unavailable", 0),
                        new(2, 2.0, 3.0, 500, 750, 0.88, true, null, 0),
                    ],
                    TotalDurationSeconds = 3.0,
                    CursorSeconds = 1.5,
                    Threshold = 0.5,
                };
                ctrl.Measure(new Size(320, 140));
                ctrl.Arrange(new Rect(0, 0, 320, 140));
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        Assert.Null(failure);
    }

    [Fact]
    public async Task SingleWindowMode_AndThresholdSeparation_WorkAsExpected()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-s001");

        // Changing display filter slider must NOT alter generation threshold.
        vm.DisplayMinScore = 0.67;
        Assert.Equal(0.50, vm.GenerationThreshold, 6);
        Assert.Equal("┄ 候选阈值 0.50", vm.GenerationThresholdLegendText);

        // Switching to window scores tab works cleanly.
        vm.SwitchToWindowScoresTabCommand.Execute(null);
        Assert.Equal(1, vm.ActiveResultTabIndex);
        Assert.True(vm.IsWindowScoresTabActive);
    }

    [Fact]
    public void QualityModels_BuildExactAndLegacyFallbackRows()
    {
        var exact = new SpikeNet2WindowScoreDto(
            0, 0.25, 1.25, 32, 160, 0.000084, true, null, 3,
            [
                new SpikeNet2SuppressedChannelDto("Fp2-F4", "above_max_uv"),
                new SpikeNet2SuppressedChannelDto("F4-C4", "above_max_uv"),
                new SpikeNet2SuppressedChannelDto("F4-avg", "below_min_uv"),
            ]);
        var winRows = SpikeNet2QualityModels.BuildWindowScoreRows([exact]);
        Assert.Single(winRows);
        Assert.Equal("0.000084", winRows[0].ScoreText);
        Assert.Equal("3/37", winRows[0].SuppressedText);
        Assert.Equal("有效", winRows[0].StatusText);

        var (rows, suppCount, _) = SpikeNet2QualityModels.BuildInputQuality([exact], null);
        Assert.Equal(3, suppCount);
        Assert.Equal(4, rows.Count);
        Assert.Equal("Fp2-F4", rows[0].LeadName);
        Assert.Equal("F4-AVG", rows[2].LeadName);
        Assert.Contains("其余 34 导", rows[3].LeadName);

        var legacy = new SpikeNet2WindowScoreDto(0, 0.0, 1.0, 0, 128, 0.12, true, null, 2);
        var (legacyRows, legacyCount, _) = SpikeNet2QualityModels.BuildInputQuality([legacy], null);
        Assert.Equal(2, legacyCount);
        Assert.Contains("重新扫描", legacyRows[0].ReasonText);
    }

    [Fact]
    public async Task InlineCandidateActions_AndMockupLabels_WorkAsExpected()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-inline");
        await vm.StartScanAsync();
        Assert.True(vm.Candidates.Count >= 1);

        var first = vm.Candidates[0];
        var seeks = new List<double>();
        vm.SeekToTimeRequested = s => seeks.Add(s);

        // ViewCandidate must seek waveform even when re-clicked on the same active row.
        vm.ViewCandidate(first);
        vm.ViewCandidate(first);
        Assert.Equal(2, seeks.Count);
        Assert.Equal(first.RepresentativeTimeSeconds, seeks[0], 6);

        // Inline review updates status directly without requiring a separate bottom bar.
        await vm.ReviewCandidateAsync(first, "confirmed");
        Assert.Equal("confirmed", vm.Candidates[0].ReviewStatus);
        Assert.Contains("阈值 0.50", vm.TrendChartTitleText);
        Assert.Contains("候选放电事件", vm.CandidatesSectionTitleText);
        Assert.StartsWith("SpikeNet2", vm.ModelVersionChipText);
    }

    [Fact]
    public void ReviewTimeViewportZoom_ZoomsPansAndResetsCleanly()
    {
        var zoom = new ReviewTimeViewportZoom();
        Assert.False(zoom.IsZoomed);
        Assert.Equal((0.0, 120.0), zoom.EffectiveRange(0.0, 120.0));

        // Zoom in around midpoint (0.5)
        Assert.True(zoom.ZoomAt(0.0, 120.0, 0.5, 0.5, 2.0));
        Assert.True(zoom.IsZoomed);
        var (s1, e1) = zoom.EffectiveRange(0.0, 120.0);
        Assert.Equal(60.0, e1 - s1, 6);
        Assert.Equal(60.0, 0.5 * (s1 + e1), 6);

        // Pan clamps to full bounds
        Assert.True(zoom.PanFrom(0.0, 120.0, s1, e1, 5.0));
        Assert.Equal((0.0, 60.0), zoom.EffectiveRange(0.0, 120.0));
        Assert.True(zoom.PanFrom(0.0, 120.0, 0.0, 60.0, -5.0));
        Assert.Equal((60.0, 120.0), zoom.EffectiveRange(0.0, 120.0));

        // Zooming out past full range automatically resets
        Assert.True(zoom.ZoomAt(0.0, 120.0, 0.5, 4.0, 2.0));
        Assert.False(zoom.IsZoomed);
        Assert.Equal((0.0, 120.0), zoom.EffectiveRange(0.0, 120.0));
    }

    [Fact]
    public void ScoreChartControl_WithViewportOverlayAndResetZoom_MeasuresWithoutThrowing()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var ctrl = new SpikeNet2ScoreChartControl
                {
                    Scores =
                    [
                        new(0, 0.0, 1.0, 0, 250, 0.15, true, null, 0),
                        new(1, 1.0, 2.0, 250, 500, 0.72, true, null, 0),
                    ],
                    TotalDurationSeconds = 2.0,
                    CursorSeconds = 0.5,
                    Threshold = 0.5,
                };
                ctrl.Measure(new Size(360, 180));
                ctrl.Arrange(new Rect(0, 0, 360, 180));
                ctrl.ResetZoom();
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        Assert.Null(failure);
    }

    [Fact]
    public void SettingsDialog_InstantiatesWithoutMissingResources()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var vm = new SpikeNet2ReviewViewModel();
                var dialog = new SpikeNet2SettingsDialog(vm);
                dialog.Close();
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        Assert.Null(failure);
    }
}

using System.Runtime.ExceptionServices;
using System.Text.Json;
using System.Windows;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Quality;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Views;
using BrainPlatform.Desktop.Modules.Review.Views.Quality;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class SignalQualityLifecycleTests : ISignalQualityClient
{
    private TaskCompletionSource<SignalQualityAssessResponse> pending = new();
    private static readonly SignalQualityAssessResponse Result = JsonSerializer.Deserialize<SignalQualityAssessResponse>(
        """{"recording_id":"r","channel_names":["O1"],"channels":[{"channel":"O1","suspected_emg":{"flagged":true},"windows":[{"start_s":10,"end_s":14,"flags":[]}]}]}""")!;

    public Task<SignalQualityDictionaryResponse> GetSignalQualityDictionaryAsync(CancellationToken token) =>
        throw new NotSupportedException();

    public Task<SignalQualityAssessResponse> AssessSignalQualityAsync(string id, SignalQualityAssessRequest request,
        CancellationToken token) => pending.Task;

    [Fact]
    public async Task ChangedInputsAndFailureRevokeSeekAndExport()
    {
        var montage = "REF";
        bool current = true;
        using var vm = new SignalQualityCenterViewModel(this, "r", () => (10, 30), () => montage, () => null, () => current);
        double? position = null;
        vm.SeekRequested += seconds => position = seconds;
        pending.SetResult(Result);
        await vm.AssessAsync();
        Assert.Contains("疑似肌电", vm.ChannelRows.Single().StatusNote);
        var cell = vm.HeatmapCells.Single();
        vm.SelectCell(cell);
        Assert.Equal(10d, position);
        position = null;
        montage = "AVG";
        Assert.Null(vm.Response);
        vm.SelectCell(cell);
        Assert.Null(position);
        Assert.Empty(vm.ChannelRows);
        await vm.AssessAsync();
        vm.SelectCell(cell);
        Assert.Null(position);
        vm.SelectedHighHz = 40;
        Assert.False(vm.CanExport);
        await vm.AssessAsync();
        pending = new();
        pending.SetException(new InvalidOperationException("failure"));
        await vm.AssessAsync();
        Assert.Null(vm.Response);
        Assert.Empty(vm.HeatmapCells);
        pending = new();
        pending.SetResult(Result);
        await vm.AssessAsync();
        current = false;
        vm.SelectCell(vm.HeatmapCells.Single());
        Assert.Null(position);
        Assert.False(vm.CanExport);
    }

    [Fact]
    public async Task LateFailureCannotOverwriteNewRun()
    {
        using var vm = new SignalQualityCenterViewModel(this, "r", () => (10, 30), () => "REF", () => null);
        var old = pending;
        var run = vm.AssessAsync();
        vm.SelectedNotchHz = null;
        pending = new();
        pending.SetResult(Result);
        await vm.AssessAsync();
        old.SetException(new InvalidOperationException("obsolete"));
        await run;
        Assert.DoesNotContain("obsolete", vm.StatusText);
        Assert.True(vm.CanExport);
        vm.Dispose();
        Assert.Null(vm.Response);
    }

    [Fact]
    public async Task DefaultsTo70HzTranslatesCodesAndComputesKpis()
    {
        var richResult = JsonSerializer.Deserialize<SignalQualityAssessResponse>(
            """
            {
              "recording_id": "r",
              "recording_key": "rec_demo",
              "algorithm_version": "signal-quality-v2",
              "threshold_version": "sq-thresholds-v1",
              "sfreq_hz": 1000,
              "effective_start_s": 0,
              "effective_end_s": 60,
              "channel_names": ["Fp1-REF", "O1-REF"],
              "channels": [
                {
                  "channel": "Fp1-REF",
                  "role": "EEG",
                  "raw_coverage_ratio": 1.0,
                  "effective_coverage_ratio": 0.95,
                  "effective_duration_s": 57.0,
                  "raw_max_ptp_uv": 240,
                  "processed_max_ptp_uv": 110,
                  "raw_line_noise_db": 35.0,
                  "processed_line_noise_reason": "LOWPASS_TRUNCATES_LINE_BAND",
                  "suspected_emg": { "flagged": true },
                  "windows": [
                    { "window_index": 0, "start_s": 0, "end_s": 4, "coverage_ratio": 1.0, "missing_ratio": 0, "flatline": false, "raw_ptp_uv": 220, "processed_ptp_uv": 90, "flags": ["ptp_anomaly"] }
                  ]
                },
                {
                  "channel": "O1-REF",
                  "role": "EEG",
                  "raw_coverage_ratio": 1.0,
                  "effective_coverage_ratio": 1.0,
                  "effective_duration_s": 60.0,
                  "raw_max_ptp_uv": 120,
                  "processed_max_ptp_uv": 80,
                  "raw_line_noise_db": 15.0,
                  "processed_line_noise_db": 2.0,
                  "line_noise_delta_db": -13.0,
                  "windows": [
                    { "window_index": 0, "start_s": 0, "end_s": 4, "coverage_ratio": 1.0, "missing_ratio": 0, "flatline": false, "raw_ptp_uv": 110, "processed_ptp_uv": 70, "flags": [] }
                  ]
                }
              ]
            }
            """)!;
        using var vm = new SignalQualityCenterViewModel(this, "r", () => (0, 60), () => "REF", () => null);
        Assert.Equal(70.0, vm.SelectedHighHz);
        Assert.True(vm.ShowEmptyState);
        Assert.False(vm.HasResult);

        pending.SetResult(richResult);
        await vm.AssessAsync();

        Assert.True(vm.HasResult);
        Assert.False(vm.ShowEmptyState);
        Assert.Equal("低通截断(<54Hz)", vm.ChannelRows[0].ProcLineNoise);
        Assert.DoesNotContain("LOWPASS_TRU", vm.ChannelRows[0].ProcLineNoise);
        Assert.Equal("240 → 110 µV", vm.ChannelRows[0].PtpComparison);
        Assert.Equal("幅值偏大 (>150 µV)", vm.HeatmapCells[0].Label);
        Assert.DoesNotContain("ptp_anomaly", vm.HeatmapCells[0].Label);
        Assert.Contains("幅值偏大 (>150 µV)", vm.HeatmapCells[0].Tooltip);
        Assert.Equal("97.5%", vm.KpiCoverageValue);
        Assert.Equal("25.0 dB", vm.KpiLineNoiseValue);
        Assert.Equal("180 µV", vm.KpiPtpValue);
        Assert.Equal("1 项提示", vm.KpiHintsValue);
        Assert.Equal("低通截断(<54Hz)", SignalQualityFormatting.TranslateReason("LOWPASS_TRUNCATES_LINE_BAND"));
    }

    [Fact]
    public void SignalQualityWindowAndHeatmap_InstantiateAndMeasureOnSta()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                using var vm = new SignalQualityCenterViewModel(null, "r", () => (0, 20), () => "REF", () => null);
                var window = new SignalQualityCenterWindow(vm);
                Assert.NotNull(window);

                var heatmap = new SignalQualityHeatmapControl
                {
                    Channels = ["Fp1-REF", "O1-REF"],
                    Cells =
                    [
                        new("Fp1-REF", 0, 0, 4, "幅值偏大", "ptp_anomaly", "#F59E0B", "tooltip 1"),
                        new("O1-REF", 0, 0, 4, "正常", "ok", "#10B981", "tooltip 2"),
                    ],
                    RangeStartS = 0,
                    RangeEndS = 4,
                    Revision = 1,
                };
                heatmap.Measure(new Size(420, 120));
                heatmap.Arrange(new Rect(0, 0, 420, 120));
                Assert.True(heatmap.DesiredSize.Height >= 60);
            }
            catch (Exception ex)
            {
                failure = ex;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) ExceptionDispatchInfo.Capture(failure).Throw();
    }
}

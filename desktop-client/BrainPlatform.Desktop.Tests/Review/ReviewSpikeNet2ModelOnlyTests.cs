using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class ReviewSpikeNet2IedTests
{
    [Fact]
    public async Task PendingFilterAndSplitPeaks_StaySeparatedFromAppliedResultDisplay()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-opts");
        Assert.True(vm.BandpassNotch);
        Assert.True(vm.SplitPeaks);
        vm.BandpassNotch = false;
        vm.SplitPeaks = false;
        await vm.StartScanAsync();

        Assert.Equal("原始宽带", vm.AppliedInputConfigText);
        Assert.Equal("按间隔合并", vm.AppliedMergeBadgeText);
        Assert.False(vm.HasPendingFilterChange);
        Assert.False(vm.HasPendingCandidateRuleChange);

        // Toggling bandpass_notch only marks pending; applied result label must NOT change before rescan.
        vm.BandpassNotch = true;
        Assert.True(vm.HasPendingFilterChange);
        Assert.Equal("原始宽带", vm.AppliedInputConfigText);
        Assert.DoesNotContain("0.5–70 Hz", vm.ModelVersionChipText);

        await vm.StartScanAsync();
        Assert.False(vm.HasPendingFilterChange);
        Assert.Equal("专用滤波 0.5–70 Hz + 50 Hz 陷波", vm.AppliedInputConfigText);
        Assert.Contains("0.5–70 Hz", vm.ModelVersionChipText);

        // Toggling split_peaks only marks pending; rebuild creates new version with 0 extra scans.
        var scanCalls = client.StartRunCalls;
        vm.SplitPeaks = true;
        Assert.True(vm.HasPendingCandidateRuleChange);
        Assert.Equal("按间隔合并", vm.AppliedMergeBadgeText);

        await vm.RebuildCandidatesAsync();
        Assert.Equal(scanCalls, client.StartRunCalls);
        Assert.False(vm.HasPendingCandidateRuleChange);
        Assert.Equal("局部峰拆分", vm.AppliedMergeBadgeText);
        Assert.Contains("局部峰拆分", vm.AppliedCandidateRulesText);

        // Export JSON carries applied rules_version, max_suppressed_channels, and privacy flags.
        var json = await vm.ExportJsonAsync();
        Assert.NotNull(json);
        var exp = JsonSerializer.Deserialize<SpikeNet2ExportResponse>(json!);
        Assert.NotNull(exp);
        Assert.Equal("spikenet2-peaks-v1", exp!.Metadata.RulesVersion);
        Assert.Equal(36, exp.Metadata.MaxSuppressedChannels);
        Assert.False(exp.Metadata.IncludeFreeNotes);
        Assert.False(exp.Metadata.IncludePathsOrIdentity);
        Assert.All(exp.Items, it => Assert.Null(it.Note));
    }

    [Fact]
    public async Task MissingScores_KeepHistoricalExportsButBlockRebuild()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client();
        await vm.LoadRecordingAsync(client, "rec-cache");
        Assert.False(vm.CanExport);
        await vm.StartScanAsync();
        Assert.True(vm.CanRebuildCandidates);
        client.ScoreCacheMissing = true;
        await vm.RefreshCurrentStateAsync();
        Assert.Empty(vm.WindowScores);
        Assert.False(vm.CanRebuildCandidates);
        await vm.RebuildCandidatesAsync();
        Assert.Equal(0, client.RebuildCalls);
        Assert.True(vm.CanExport);
        Assert.NotNull(await vm.ExportCsvAsync());
        Assert.NotNull(await vm.ExportJsonAsync());
        await vm.LoadRecordingAsync(new FakeSpikeNet2Client(), "other");
        Assert.False(vm.CanExport);
    }

    [Fact]
    public async Task LowSfreq_BlocksBandpassNotchAndExplainsConstraint()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client { SourceSfreqHz = 128.0 };
        await vm.LoadRecordingAsync(client, "rec-128");
        Assert.True(vm.IsLowSfreqForFilter);
        Assert.Contains("128 Hz", vm.LowSfreqFilterNoticeText);
        Assert.True(vm.CanRequestScan);

        vm.BandpassNotch = true;
        Assert.False(vm.CanRequestScan);
        Assert.True(vm.HasError);
        Assert.Contains("140 Hz", vm.ErrorMessage);
    }

    [Fact]
    public async Task SwitchingRecordings_ClearsDraftsAndEchoesUnknownVersionsHonestly()
    {
        var vm = new SpikeNet2ReviewViewModel();
        var client = new FakeSpikeNet2Client
        {
            ForcedContractVersion = "spikenet2-ied-input-v99-future",
            ForcedRulesVersion = "spikenet2-custom-future-v9",
        };
        await vm.LoadRecordingAsync(client, "rec-future");
        vm.ScanStartSecondsText = "10";
        vm.ScanEndSecondsText = "50";
        vm.RebuildThresholdText = "0.75";
        vm.RebuildMergeGapText = "1.25";
        vm.RebuildMaxSuppressedText = "12";
        vm.BandpassNotch = false;
        vm.SplitPeaks = false;
        await vm.StartScanAsync();

        Assert.True(vm.HasUnknownContractVersion);
        Assert.Contains("spikenet2-ied-input-v99-future", vm.AppliedInputConfigText);
        Assert.True(vm.HasUnknownRulesVersion);
        Assert.Equal("spikenet2-custom-future-v9", vm.AppliedMergeBadgeText);

        // Switching to a fresh recording clears every draft and confirmation.
        await vm.LoadRecordingAsync(new FakeSpikeNet2Client(), "rec-fresh");
        Assert.Equal("", vm.ScanStartSecondsText);
        Assert.Equal("", vm.ScanEndSecondsText);
        Assert.Equal("0.50", vm.RebuildThresholdText);
        Assert.Equal("0.50", vm.RebuildMergeGapText);
        Assert.Equal("36", vm.RebuildMaxSuppressedText);
        Assert.True(vm.BandpassNotch);
        Assert.True(vm.SplitPeaks);
        await vm.StartScanAsync();
        Assert.True(vm.IsCurrentRunFiltered);
        Assert.True(vm.IsCurrentVersionSplitPeaks);
        Assert.False(vm.HasUnknownContractVersion);
    }
}

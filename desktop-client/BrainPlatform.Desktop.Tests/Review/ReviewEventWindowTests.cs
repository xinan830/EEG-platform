using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public async Task Selected_event_windows_reach_comparison_without_mutating_previous_side()
    {
        await using var vm = CursorReview(new RbpLinkClient());
        await vm.InitializeAsync();
        var comparison = vm.ComparisonWorkbench;
        foreach (var sample in new[] { 15000L, 45000L })
        {
            var w = ReviewWindowResolver.FromEvent(sample, 0, 20, vm.DurationSeconds, vm.SamplingRateHz);
            await vm.ApplySessionAsync(w.StartSeconds, w.EndSeconds, false, ["connectivity", "source_localization"], null);
            vm.FocusAnalysisSlot("connectivity");
            if (comparison.SideA is null) comparison.FreezeSideA(vm.CaptureFrozenComparisonSide("A"));
            else comparison.FreezeSideB(vm.CaptureFrozenComparisonSide("B"));
        }
        Assert.Equal((20d, 40d), (comparison.SideA!.StartSeconds, comparison.SideA.EndSeconds));
        Assert.Equal((80d, 100d), (comparison.SideB!.StartSeconds, comparison.SideB.EndSeconds));
    }

    [Fact]
    public async Task Missing_psd_map_requires_explicit_spectrum_selection()
    {
        await using var vm = CursorReview(new RbpLinkClient(), "psd", new PanelProvider("psd"));
        await vm.InitializeAsync();
        await vm.SeekAsync(60);
        await vm.OpenAnalysisAsync("psd");
        Assert.False(vm.HasAcceptedLinkSource("psd"));
        Assert.Contains("频谱", vm.SourceFailureMessage("psd"));
        vm.PsdAnalysis.SelectedView = "频谱";
        Assert.True(vm.HasAcceptedLinkSource("psd"));
    }
}

public class ReviewEventWindowTests
{
    [Theory]
    [InlineData(0, 0, 0, 500)]
    [InlineData(600, 0, 350, 850)]
    [InlineData(999, 0, 500, 1000)]
    [InlineData(123, 13, 123, 136)]
    public void Event_uses_recording_samples(long sample, long length, long first, long stop)
    {
        var window = ReviewWindowResolver.FromEvent(sample, length, 2, 4, 250).OnSampleGrid();
        Assert.Equal(first, window.StartSample);
        Assert.Equal(stop, window.EndSample);
    }

    [Fact]
    public void Rejects_overrun_instead_of_truncating_original_interval() =>
        Assert.Throws<ArgumentException>(() => ReviewWindowResolver.FromEvent(999, 2, 2, 4, 250));
}

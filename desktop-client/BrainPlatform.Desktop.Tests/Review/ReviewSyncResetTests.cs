using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public async Task Reset_all_links_restores_locked_rbp_and_clears_link_state()
    {
        var configuration = Configuration();
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3", "F4", "Fz", "Pz"]), [], []);
        var manifest = Manifest(configuration);
        var provider = new PanelProvider("rbp");
        var recorded = new RegisteredRecording(manifest.SessionId.ToString("N"), "fixture", ".wpf", "now", 500, 100,
            ["F3", "F4", "Fz", "Pz", "Oz", "F7"], "sha");
        await using var vm = new RecordingReviewViewModel(new FakeReader(manifest, 100), catalog,
            recordingDirectory: "_temp/sync-reset-fixture",
            analysisCoordinators: [new ReviewAnalysisCoordinator(provider)],
            registeredAnalysisRecording: recorded);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync("rbp");

        var slot = Assert.Single(vm.OpenAnalysisSlots);
        slot.UnlockedRbpRunRequest = slot.ActiveRunRequest;
        vm.RbpAnalysis.LockWindow(20, 40);

        var link = new ReviewAnalysisLinkCoordinator();
        var snapshot = new ReviewAnalysisLinkSnapshot(
            link.NextRevision(), "recording", "sha", "montage", "REF", "prep", "psd", "PSD",
            new ReviewLinkedWindow(20, 40, 2000, 4000, 100, "linked"),
            new ReviewLinkedBand("alpha", 8, 13, null, "bandpass", "Alpha"), "F3", ["F3", "F4"], "digest");
        var runtime = new ReviewLinkTargetRuntimeInfo(
            "rbp", "RBP", true, true, 100, false, null, ["F3", "F4"], ["F3", "F4"], [],
            20, 40, "alpha", null, null, "F3", null);
        var preview = ReviewLinkCapabilities.EvaluateTarget("rbp", snapshot, runtime);
        Assert.True(preview.CanApply);
        vm.LinkCoordinator.Apply(snapshot, preview, LinkApplyMode.ApplyOnce, LinkFieldScope.All);

        await vm.ResetAllAnalysisLinksAsync();

        Assert.Null(vm.LinkCoordinator.GetTargetState("rbp"));
        Assert.False(vm.RbpAnalysis.IsWindowLocked);
        Assert.NotEmpty(provider.Configurations);
        Assert.Equal(5, provider.Configurations[^1].GetProperty("dynamic_window_s").GetDouble());
    }
}

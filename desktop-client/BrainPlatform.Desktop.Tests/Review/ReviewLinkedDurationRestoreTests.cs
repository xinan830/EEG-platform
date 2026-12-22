using System.Reflection;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public async Task Linked_duration_restore_returns_target_to_its_previous_selection()
    {
        var configuration = Configuration();
        var profile = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(profile, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(profile)], []);
        var montage = new HistoricalMontageDescriptor(profile.Id, "r1", "fingerprint", profile.Name, true,
            true, null, [new("F3-REF", "F3-REF", "F3", "V", true, null)], profile.Id);
        var coordinator = new ReviewAnalysisCoordinator(new PanelProvider("connectivity")
        {
            MontageCatalogue = [montage],
        });
        var registered = new RegisteredRecording(
            Guid.NewGuid().ToString("N"), "duration.edf", ".edf", "sha", 200.0, 100.0,
            ["O1", "O2", "Fz"], "r1", [montage]);

        await using var vm = new RecordingReviewViewModel(
            new FakeReader(Manifest(configuration), 100), catalog,
            recordingDirectory: "_temp/linked-duration-restore-fixture",
            analysisCoordinators: [coordinator], registeredAnalysisRecording: registered);
        await vm.InitializeAsync();

        vm.ConnectivityAnalysis.SelectedWindowSeconds = 60.0d;
        var sync = typeof(RecordingReviewViewModel).GetMethod(
            "SyncLinkedDurationOption", BindingFlags.Instance | BindingFlags.NonPublic);
        Assert.NotNull(sync);
        sync!.Invoke(vm, ["connectivity", new ReviewLinkedWindow(10, 30, 2000, 6000, 200, "linked")]);

        Assert.Equal(20.0d, vm.ConnectivityAnalysis.SelectedWindowSeconds);
        vm.RestoreLinkedDurationOption("connectivity");
        Assert.Equal(60.0d, vm.ConnectivityAnalysis.SelectedWindowSeconds);
    }
}

using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Views;
using BrainPlatform.Desktop.Tests.Shared;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Fact]
    public void ImportedMontageSelectorRendersLabelsAtABoundedWidth()
    {
        WpfTestApplication.Run(() =>
        {
            var original = new HistoricalMontageDescriptor("input-" + new string('a', 64), "1", "hash",
                "原始导联", false, true, null, []);
            var average = original with { Id = "input-avg", Label = "平均参考 (AVG)" };
            var view = new RecordingReviewView();
            var selector = Assert.IsType<ComboBox>(view.FindName("ImportedMontageSelector"));
            selector.DataContext = new
            {
                ImportedInputs = new[] { original, average }, ImportedSelection = original, HasImportedInputs = true,
            };

            static string SelectedText(DependencyObject element)
            {
                if (element is TextBlock text) return text.Text;
                return string.Concat(Enumerable.Range(0, VisualTreeHelper.GetChildrenCount(element))
                    .Select(index => SelectedText(VisualTreeHelper.GetChild(element, index))));
            }

            foreach (var montage in new[] { original, average })
            {
                selector.SelectedItem = montage;
                view.Measure(new Size(1280, 720));
                view.Arrange(new Rect(0, 0, 1280, 720));
                view.UpdateLayout();
                Assert.Equal(montage.Label, SelectedText(selector));
                Assert.InRange(selector.ActualWidth, 1, 228);
            }
        });
    }

    [Fact]
    public async Task ImportedReferenceIsRestoredWithTheOriginalMontageSelected()
    {
        var originalManifest = Manifest(Configuration());
        var manifest = originalManifest with
        {
            PayloadFormat = "edf-bdf",
            Channels = [originalManifest.Channels[0], new AcquisitionChannel(1, 1, "F4", AcquisitionChannelKind.Reference, "V")],
        };
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["F3", "F4"]), [], []);
        var descriptor = new HistoricalMontageDescriptor("input-test", "1", "hash", "原始导联",
            false, true, null,
            new[] { "F3", "F4" }.Select(label => new HistoricalMontageOutput(label, label, label, "V", true, null,
                new HistoricalMontageFormula(label, "originalhardwarereference", []))).ToArray(),
            SnapshotSource: "import_reference_declaration");
        var average = new HistoricalMontageDescriptor("input-avg", "1", "avg-hash", "平均参考",
            false, true, null,
            [new HistoricalMontageOutput("F3-AVG", "F3-AVG", "F3", "V", true, null,
                new HistoricalMontageFormula("F3", "mean", ["F3", "F4"]))], SnapshotSource: "import_derived");
        var recording = new RegisteredRecording(manifest.SessionId.ToString("N"), "sample.edf", ".edf",
            "", 500, 10, ["F3", "F4"], null, [descriptor, average]);
        await using var vm = new RecordingReviewViewModel(new FakeReader(manifest), catalog,
            registeredAnalysisRecording: recording);
        Assert.True(vm.HasImportedInputs);
        Assert.Same(descriptor, vm.ImportedSelection);
        Assert.Equal(descriptor.Id, vm.WorkspaceMontageSelection.Capture().ConfirmedRawId);
        Assert.Null(vm.CurrentViewingMontage);
        await vm.InitializeAsync();
        Assert.Equal(["F3", "F4"], vm.CurrentFrame!.OutputChannelNames);
        Assert.Equal(["F3-REF", "F4-REF"], vm.CurrentFrame.WaveformLabels);
        Assert.Equal(1e-6, vm.CurrentFrame.Segments[0].Channels[0].Values[0]);
        await using var other = new RecordingReviewViewModel(new FakeReader(manifest), catalog,
            registeredAnalysisRecording: recording);
        await vm.ChooseImportedInputAsync(average);
        Assert.Same(average, vm.ImportedSelection);
        Assert.Equal(average.Id, vm.WorkspaceMontageSelection.Capture().Projection!.Id);
        Assert.Equal(["F3-AVG"], vm.CurrentFrame!.WaveformLabels);
        await vm.ChooseImportedInputAsync(descriptor);
        Assert.Equal(["F3-REF", "F4-REF"], vm.CurrentFrame!.WaveformLabels);
        Assert.Same(descriptor, other.ImportedSelection);
    }

    [Fact]
    public async Task OnlineProfileAutoSelectsAndSwitchesBackWithoutChangingAlgorithmSelection()
    {
        var configuration = Configuration();
        var original = Profile("采集导联", configuration);
        var catalog = new RecordingMontageCatalogResult(original, AcquisitionMontageStatus.Available,
            new RawSignalViewDefinition(["F3"]), [new CompatibleRecordingMontage(original)], []);
        await using var viewModel = new RecordingReviewViewModel(new FakeReader(Manifest(configuration)), catalog);
        await viewModel.InitializeAsync();
        var algorithm = viewModel.WorkspaceMontageSelection.Capture();
        var temporary = TemporaryMontageFixture.Create(configuration);
        var transitionFrames = new List<(bool Compatible, bool TemporaryFrame)>();
        viewModel.Preprocessing.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(viewModel.Preprocessing.IsDisplayMontageCompatible))
                transitionFrames.Add((viewModel.Preprocessing.IsDisplayMontageCompatible, viewModel.CurrentFrame!.HasTemporaryMontage));
        };

        await viewModel.SetTemporaryWaveformMontageAsync(temporary);

        Assert.Same(temporary, viewModel.CurrentViewingMontage);
        Assert.Contains(temporary, viewModel.CompatibleViewingMontages);
        Assert.Same(algorithm, viewModel.WorkspaceMontageSelection.Capture());
        Assert.Equal("在线导联", viewModel.CurrentFrame!.ViewingMontageName);
        Assert.True(viewModel.CurrentFrame.HasTemporaryMontage);
        Assert.False(viewModel.Preprocessing.IsDisplayMontageCompatible);
        Assert.Equal((false, false), transitionFrames[0]);

        await viewModel.SelectViewingMontageAsync(original);
        Assert.Same(original, viewModel.CurrentViewingMontage);
        Assert.Same(algorithm, viewModel.WorkspaceMontageSelection.Capture());
        Assert.False(viewModel.CurrentFrame!.HasTemporaryMontage);
        Assert.True(viewModel.Preprocessing.IsDisplayMontageCompatible);
        Assert.Equal((true, false), transitionFrames[1]);
        await viewModel.SelectViewingMontageAsync(temporary);
        Assert.Same(temporary, viewModel.CurrentViewingMontage);
        Assert.False(viewModel.Preprocessing.IsDisplayMontageCompatible);
        Assert.Same(algorithm, viewModel.WorkspaceMontageSelection.Capture());

        var replacement = temporary with { Name = "新在线配置", Revision = 2 };
        await viewModel.SetTemporaryWaveformMontageAsync(replacement);
        Assert.Same(replacement, viewModel.CurrentViewingMontage);
        Assert.False(viewModel.Preprocessing.IsDisplayMontageCompatible);
        Assert.DoesNotContain(temporary, viewModel.CompatibleViewingMontages);
        Assert.Same(algorithm, viewModel.WorkspaceMontageSelection.Capture());
        await viewModel.DisposeAsync();
        Assert.Null(viewModel.TemporaryWaveformMontage);
    }

    [Fact]
    public async Task TemporaryMontage_SuspendsWhileNewWaveformFrameIsStillLoading()
    {
        var configuration = Configuration();
        var reader = new DeferredNavigationReader(Manifest(configuration));
        await using var vm = new RecordingReviewViewModel(reader, NavigationCatalog(Profile("REF", configuration)));
        await vm.InitializeAsync();
        var selection = vm.WorkspaceMontageSelection.Capture();
        var seek = vm.SeekAsync(50);
        await reader.Started.Task.WaitAsync(TimeSpan.FromSeconds(3));
        var transition = vm.SetTemporaryWaveformMontageAsync(TemporaryMontageFixture.Create(configuration));
        Assert.False(vm.Preprocessing.IsDisplayMontageCompatible);
        Assert.False(vm.CurrentFrame!.HasTemporaryMontage);
        reader.Release.SetResult();
        await Task.WhenAll(seek, transition);
        Assert.True(vm.CurrentFrame!.HasTemporaryMontage);
        Assert.False(vm.Preprocessing.IsDisplayMontageCompatible);
        Assert.Same(selection, vm.WorkspaceMontageSelection.Capture());
        await vm.SelectViewingMontageAsync(selection.SelectedMontage);
        Assert.True(vm.Preprocessing.IsDisplayMontageCompatible);
    }
}

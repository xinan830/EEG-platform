using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Faa;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    private static HistoricalMontageDescriptor ReferencedSnapshot(string reference)
    {
        string[] sites = ["Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T7", "C3", "Cz", "C4", "T8",
            "P7", "P3", "Pz", "P4", "P8", "O1", "O2", "M1", "M2"];
        var outputs = sites.Where(s => s != reference).Select(site =>
            new HistoricalMontageOutput($"{site}-{reference}", $"{site}-{reference}", site, "V", true,
                null, new(site, "channel", [reference]))).ToArray();
        return new(reference, "r1", "fingerprint", reference, true, true, null, outputs, reference);
    }

    [Theory]
    [InlineData("M1")]
    [InlineData("Cz")]
    public async Task Registered_formula_governs_source_preview_and_direct_request(string reference)
    {
        var montage = ReferencedSnapshot(reference);
        var names = montage.Outputs.Select(o => o.Id).ToArray();
        Assert.Equal(($"F3-{reference}", $"F4-{reference}"), FaaSources.Select(names, montage));
        Assert.Equal(new[] { $"Fz-{reference}", $"Pz-{reference}", $"O1-{reference}", $"O2-{reference}" },
            CorticalHaiSources.Select(names, montage));
        Assert.True(AnalysisMontageEligibility.IsBrainbeatPair(montage, $"Fz-{reference}", $"Pz-{reference}"));
        Assert.Null(AnalysisMontageEligibility.BlockReason("connectivity", montage));
        var (client, calls) = TrackedWindowClient("source_localization");
        await using var vm = CursorReview(client, reference: reference, registeredMontage: montage);
        await vm.InitializeAsync();
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(50, 80, null, null, 500, "test"));
        var preview = Assert.Single(vm.PreviewLinks(snap, ["source_localization"], LinkFieldScope.TimeWindow));
        Assert.Equal($"REF({reference})", snap.SelectedReference);
        await vm.OpenAnalysisAsync("source_localization");
        if (reference == "Cz")
        {
            Assert.False(preview.CanApply);
            Assert.Contains("缺少 Cz", preview.BlockingReason);
            Assert.Contains("缺少 Cz", vm.GetOpenSlot("source_localization")!.DispatchNotice);
            Assert.Equal(0, calls());
        }
        else
        {
            Assert.True(preview.CanApply, preview.BlockingReason);
            Assert.Equal(1, calls());
        }
    }

    [Fact]
    public void Mixed_negative_is_not_reported_as_first_reference()
    {
        var montage = ReferencedSnapshot("M1");
        var outputs = montage.Outputs.ToArray();
        outputs[^1] = outputs[^1] with { Formula = new("M2", "channel", ["Cz"]) };
        montage = montage with { Outputs = outputs };
        Assert.Contains("共同参考", AnalysisMontageEligibility.BlockReason("microstates", montage));
        Assert.False(AnalysisMontageEligibility.IsBrainbeatPair(montage, "Fz-M1", "Pz-M1"));
        Assert.Null(AnalysisMontageEligibility.BlockReason("psd", montage));
    }

    [Fact]
    public void Registered_reference_requires_consistent_names_and_independent_positives()
    {
        var snapshot = ReferencedSnapshot("M1");
        var first = snapshot.Outputs[0];
        foreach (var outputs in new HistoricalMontageOutput[][]
        {
            [first], [first, first], [first, snapshot.Outputs[1] with { Id = "Fp2-Cz" }],
            [first, snapshot.Outputs[1] with { Role = "C3" }]
        })
            Assert.Equal("UNKNOWN", AnalysisMontageEligibility.Reference(snapshot with { Outputs = outputs }, null));
        Assert.Contains("导联不可用", ReviewInputNotice.FromCode("NETWORK_REQUIRES_COMMON_REFERENCE"));
    }

    [Theory]
    [InlineData("connectivity")]
    [InlineData("dynamic_connectivity")]
    [InlineData("envelope_cap")]
    [InlineData("gaussian_hmm")]
    [InlineData("microstates")]
    public async Task Mixed_reference_blocks_preview_direct_and_retry(string panel)
    {
        var snapshot = ReferencedSnapshot("M1");
        var outputs = snapshot.Outputs.Select((o, i) =>
        {
            var id = o.Role + (i == 0 ? "-REF" : "-AVG");
            return o with { Id = id, Label = id, Formula = i == 0
                ? new(o.Role, "originalhardwarereference", []) : new(o.Role, "mean", ["F3", "F4"]) };
        }).ToArray();
        var (client, calls) = TrackedWindowClient(panel);
        await using var vm = CursorReview(client, reference: "M1", registeredMontage: snapshot with { Outputs = outputs });
        await vm.InitializeAsync();
        var snap = vm.CaptureLinkSnapshot("rbp", new ReviewLinkedWindow(50, 80, null, null, 500, "test"));
        var preview = Assert.Single(vm.PreviewLinks(snap, [panel], LinkFieldScope.TimeWindow));
        Assert.False(preview.CanApply);
        Assert.Contains("共同参考", preview.BlockingReason);
        await vm.OpenAnalysisAsync(panel);
        var slot = vm.GetOpenSlot(panel)!;
        Assert.Contains("共同参考", slot.DispatchNotice);
        await vm.RetryPanelAsync(slot);
        Assert.Contains("共同参考", slot.DispatchNotice);
        Assert.Equal(0, calls());
    }

    [Theory]
    [InlineData("M1", true)]
    [InlineData("Cz", true)]
    [InlineData("M1", false)]
    public async Task Referenced_map_controls_link_and_preserves_numeric_window(string reference, bool ready)
    {
        var montage = ReferencedSnapshot(reference);
        var provider = new MappedRbpProvider { MontageCatalogue = [montage] };
        var client = new RbpLinkClient();
        await using var vm = CursorReview(client, provider: provider, reference: reference, registeredMontage: montage);
        await vm.InitializeAsync();
        await vm.SeekAsync(52);
        await vm.OpenAnalysisAsync("rbp");
        vm.RbpAnalysis.SelectedChart = "脑电地形图";
        var dialog = new AnalysisLinkDialogViewModel(vm, "rbp") { EndSecondsText = "80", StartSecondsText = "50" };
        foreach (var target in dialog.Targets)
            target.IsSelected = target.TargetPanelId == "connectivity";
        var applying = dialog.ApplySelectedAsync();
        Assert.Equal(0, client.Calls);
        var map = MappedRbpProvider.Map(50, 80);
        if (!ready)
        {
            var point = new TopomapPoint("F3-M1", null, null, null, 0.2, "excluded",
                "bipolar_or_derived_output_has_no_spatial_rule");
            map = map with { Status = "unavailable", Fields = [map.Fields[0] with { Status = "unavailable", Points = [point] }] };
        }
        provider.Pending.SetResult(map);
        await applying.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.True(vm.RbpAnalysis.HasResult, DescribeRbp(vm, dialog));
        Assert.Equal(ready ? 1 : 0, client.Calls);
        if (ready) Assert.Empty(dialog.OverrideError);
        else
        {
            Assert.Contains("共同参考", dialog.OverrideError);
            Assert.Contains("共同参考", vm.RbpAnalysis.StatusText);
            Assert.Contains("共同参考", vm.GetOpenSlot("rbp")!.DispatchNotice);
            Assert.False(vm.HasAcceptedLinkSource("rbp"));
            vm.RbpAnalysis.SelectedChart = "单窗占比图";
            Assert.DoesNotContain("共同参考", vm.RbpAnalysis.StatusText);
            Assert.True(vm.HasAcceptedLinkSource("rbp"), vm.GetOpenSlot("rbp")!.DispatchNotice);
        }
    }

    [Fact]
    public async Task First_registration_validates_the_entire_snapshot_before_requesting_a_network()
    {
        var snapshot = ReferencedSnapshot("M1");
        var rows = snapshot.Outputs.ToArray();
        rows[^1] = rows[^1] with { Id = "M2-Cz", Label = "M2-Cz", Formula = new("M2", "channel", ["Cz"]) };
        var provider = new PanelProvider("rbp") { MontageCatalogue = [snapshot with { Outputs = rows }] };
        var (client, calls) = TrackedWindowClient("connectivity");
        await using var vm = CursorReview(client, reference: "M1", provider: provider, lazyRegistration: true);
        await vm.InitializeAsync();
        await vm.OpenAnalysisAsync("connectivity");
        Assert.Equal(1, provider.Registrations);
        Assert.Contains("共同参考", vm.GetOpenSlot("connectivity")!.DispatchNotice);
        Assert.Equal(0, calls());
    }

    [Fact]
    public void Quality_notice_separates_partial_results_from_rejected_windows()
    {
        var partial = ReviewSpectralFixture.Window("psd", quality: "partial");
        Assert.Contains("部分可用", ReviewInputNotice.ForWindow(partial));
        Assert.Null(ReviewInputNotice.ForWindow(ReviewSpectralFixture.Window("psd")));
        var rejected = partial with { Status = "failed", ReasonCodes = ["STFT_WINDOW_QUALITY_GATE_FAILED"] };
        Assert.Contains("质量拒算", ReviewInputNotice.ForWindow(rejected));
        Assert.Contains("质量拒算", ReviewInputNotice.FromCode("REJECTED_ARTIFACT_INTERVAL"));
    }
}

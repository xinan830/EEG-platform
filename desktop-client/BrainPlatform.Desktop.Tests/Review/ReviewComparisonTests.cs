using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Comparison;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewComparisonTests
{
    [Fact]
    public void Unconfigured_preprocessing_uses_backend_default_without_losing_explicit_notch_off()
    {
        var side = new ComparisonSideRequest("rec","A",0,20,"m","REF",["Fp1"],NotchHz:null);
        var json = System.Text.Json.JsonSerializer.SerializeToElement(side);
        Assert.False(json.TryGetProperty("preprocessing", out _));
        Assert.Equal(System.Text.Json.JsonValueKind.Null, json.GetProperty("notch_hz").ValueKind);
    }

    [Fact]
    public void WorkbenchLoadsInSta()
    {
        Exception? error = null;
        var thread = new Thread(() =>
        {
            try
            {
                var window = new BrainPlatform.Desktop.Modules.Review.Views.ComparisonWorkbenchWindow(
                    new ComparisonWorkbenchViewModel());
                window.Measure(new System.Windows.Size(1060,720));
                window.Close();
            }
            catch (Exception ex) { error = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        Assert.True(thread.Join(TimeSpan.FromSeconds(15)));
        Assert.Null(error);
    }

    private sealed class FakeComparisonClient : IComparisonClient
    {
        public TaskCompletionSource? Delay { get; set; }
        public int PreviewCalls { get; private set; }
        public int ComputeCalls { get; private set; }
        public ComparisonPreviewRequest? LastPreviewRequest { get; private set; }

        public async Task<ComparisonPreviewResponse> PreviewComparisonAsync(
            ComparisonPreviewRequest request, CancellationToken cancellationToken = default)
        {
            PreviewCalls++;
            LastPreviewRequest = request;
            var sa = Summary(request.SideA);
            var sb = Summary(request.SideB);
            if (Delay != null) await Delay.Task;
            return new ComparisonPreviewResponse(
                "cmp-1", "req-1", "eeg-comparison-v1", "prev-dig",
                request.SideA.RecordingId == request.SideB.RecordingId, "same_recording", null,
                sa, sb, [new("rbp", "comparable", [], "pp", "B-A", default, [])]);
        }

        public Task<ComparisonComputeResponse> ComputeComparisonAsync(
            ComparisonComputeRequest request, CancellationToken cancellationToken = default)
        {
            ComputeCalls++;
            var sa = Summary(request.SideA);
            var sb = Summary(request.SideB);
            return Task.FromResult(new ComparisonComputeResponse(
                "cmp-1", "req-2", "eeg-comparison-v1", "prev-dig",
                request.SideA.RecordingId == request.SideB.RecordingId, "same_recording", null,
                sa, sb, [new("rbp", "comparable", [], "pp", "B-A", default, Enumerable.Range(1, 231)
                    .Select(i => System.Text.Json.JsonSerializer.SerializeToElement(new { channel = $"C{i}" })).ToArray())],
                "project_key,subject_key,pair_id,condition,metric,band,region_or_channel,a,b,delta,unit,direction,status,reason\n",
                "{\"direction\":\"B-A\"}", "sha-export-123456"));
        }

        private static ComparisonSideSummaryDto Summary(ComparisonSideRequest s) => new(
            s.RecordingId, s.ConditionLabel, "sha", s.MontageId, s.SelectedReference, s.SelectedReference,
            s.StartSeconds, s.EndSeconds, s.StartSeconds, s.EndSeconds, s.EndSeconds - s.StartSeconds,
            250.0, 1, ["O1"], "prep");
    }

    [Fact]
    public async Task Frozen_sides_strip_ica_on_cross_recording_clone_and_invalidate_on_clear_or_swap()
    {
        var client = new FakeComparisonClient();
        var vm = new ComparisonWorkbenchViewModel(client);

        var prepWithIca = new OfflinePreprocessingConfigPayload(
            new BadChannelConfigPayload("none", []),
            new ArtifactRejectionConfigPayload("none", null, null),
            new ArtifactRemovalConfigPayload("ica_infomax", ["EOG1"], false, null, 3.0, [0, 2], "0123456789abcdef01234567"));
        var sideA = new FrozenComparisonSide(
            "rec-1", "Rec1", "sha1", "睁眼 A", 10.0, 30.0, "m-ref", "REF", ["O1", "O2"],
            1.0, 40.0, 50.0, "alpha", "wpli", 2.0, 40.0, "fixed", prepWithIca, "dig-a");
        var sideB = sideA.CloneMigratableParametersFor(
            "rec-2", "Rec2", "sha2", "m-ref", "REF", ["O1", "O2"], "闭眼 B", 15.0, 35.0);

        // Cloning migratable params to another recording MUST NOT copy ICA human confirmation
        Assert.NotNull(sideB.Preprocessing);
        Assert.Equal("none", sideB.Preprocessing!.ArtifactRemoval.Method);
        Assert.Null(sideB.Preprocessing.ArtifactRemoval.IcaFitFingerprint);
        Assert.Null(sideB.Preprocessing.ArtifactRemoval.IcaExcludeComponents);

        vm.FreezeSideA(sideA);
        vm.FreezeSideB(sideB);
        Assert.False(vm.CanCompute);
        vm.FreezeSideB(sideA with { ConditionLabel = "闭眼 B", StartSeconds = 15, EndSeconds = 35 });
        client.Delay = new();
        var pending = vm.RunComputeAsync();
        vm.SwapSides();
        client.Delay.SetResult();
        await pending;
        Assert.Null(vm.PreviewResponse);
        Assert.False(vm.CanExport);
        Assert.Equal(0, client.ComputeCalls);
        vm.SwapSides();
        client.Delay = null;
        await vm.RunComputeAsync();
        Assert.True(vm.CanExport);
        vm.SelectedMetricTab = "rbp";
        Assert.Equal(231, vm.MetricRows.Count);
        Assert.Contains("同一份录音", vm.ComparabilityBanner);
        Assert.Contains("可比较", Assert.Single(vm.MetricSummaryLines));
        Assert.Equal("C231", vm.MetricRows[^1].RegionOrChannel);
        Assert.Contains("有效 1 导", vm.SideADisplay);
        Assert.Contains("有效 1 导", vm.SideBDisplay);
        Assert.Equal(1, client.ComputeCalls);

        // Swapping invalidates old compute result immediately
        vm.SwapSides();
        Assert.Contains("待预检", vm.SideADisplay);
        Assert.False(vm.CanExport);
        Assert.Equal("闭眼 B", vm.SideA!.ConditionLabel);
        Assert.Equal("睁眼 A", vm.SideB!.ConditionLabel);

        // Clearing one side keeps the other and revokes export
        await vm.RunComputeAsync();
        Assert.True(vm.CanExport);
        vm.ClearSideB();
        Assert.NotNull(vm.SideA);
        Assert.Null(vm.SideB);
        Assert.False(vm.CanExport);
    }
}

using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class ReviewPreprocessingTests
{
    [Fact]
    public async Task IcaConfirmation_PublishesOnlyAfterAcknowledgmentIncludingKeepAll()
    {
        var client = new DecisionClient();
        using var vm = CreateViewModel(client, out _);
        var report = await vm.InspectIcaForDialogAsync();
        var confirmation = vm.ConfirmIcaSelectionAsync([], report.IcaFitFingerprint);
        Assert.True(vm.IsBusy);
        Assert.Null(vm.IcaFitFingerprint);
        Assert.Null(vm.ConfirmedIcaExcluded);
        client.Release.SetResult();
        await confirmation;
        Assert.Equal(report.IcaFitFingerprint, vm.IcaFitFingerprint);
        Assert.Empty(vm.ConfirmedIcaExcluded!);
        Assert.Contains("已保存", vm.StatusMessage);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task IcaConfirmation_RejectsTransportFailureAndMismatchedAcknowledgment(bool mismatch)
    {
        var client = new DecisionClient { FailSave = !mismatch, Mismatch = mismatch };
        using var vm = CreateViewModel(client, out _);
        var report = await vm.InspectIcaForDialogAsync();
        var confirmation = vm.ConfirmIcaSelectionAsync([], report.IcaFitFingerprint);
        client.Release.SetResult();
        await Assert.ThrowsAnyAsync<Exception>(() => confirmation);
        Assert.Null(vm.IcaFitFingerprint);
        Assert.Null(vm.ConfirmedIcaExcluded);
        Assert.Contains("尚未应用", vm.StatusMessage);
        Assert.False(vm.IsBusy);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task IcaConfirmation_InputChangeDiscardsLateAcknowledgmentEvenIfTransportIgnoresCancellation(bool failSave)
    {
        var client = new DecisionClient { FailSave = failSave };
        using var vm = CreateViewModel(client, out _);
        var report = await vm.InspectIcaForDialogAsync();
        var confirmation = vm.ConfirmIcaSelectionAsync([0], report.IcaFitFingerprint);
        vm.InvalidateSignalInputs();
        var resetStatus = vm.StatusMessage;
        client.Release.SetResult();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => confirmation);
        Assert.Null(vm.IcaFitFingerprint);
        Assert.Null(vm.ConfirmedIcaExcluded);
        Assert.Equal(resetStatus, vm.StatusMessage);
    }

    private sealed class DecisionClient : FakePreprocessingClient
    {
        public TaskCompletionSource Release { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public bool FailSave { get; init; }
        public bool Mismatch { get; init; }

        public override async Task<IcaReviewDecisionResponse> SaveIcaReviewDecisionAsync(
            string recordingId, IcaReviewDecisionRequest request, CancellationToken cancellationToken = default)
        {
            await Release.Task;
            if (FailSave) throw new HttpRequestException("无法保存决策");
            var response = await base.SaveIcaReviewDecisionAsync(recordingId, request, cancellationToken);
            return Mismatch ? response with { Decision = response.Decision! with { UserExcludedComponents = [1] } } : response;
        }
    }
}

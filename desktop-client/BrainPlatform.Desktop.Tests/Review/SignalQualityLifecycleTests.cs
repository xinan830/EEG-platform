using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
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
}

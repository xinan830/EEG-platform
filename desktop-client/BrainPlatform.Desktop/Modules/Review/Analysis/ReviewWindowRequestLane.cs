using BrainPlatform.Desktop.Modules.Review.Analysis.Linking;
using BrainPlatform.Desktop.Modules.Review.ViewModels;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

/// <summary>One UI-owned lane per solver. Only its running job and newest replacement can exist.</summary>
internal sealed class ReviewWindowRequestLane
{
    internal sealed record Key(ReviewAnalysisCardViewModel Slot, ReviewLinkedWindow Range,
        ReviewWindowInputs Inputs, CancellationToken ExternalToken);

    private sealed record Job(Key Key, bool Debounce, CancellationToken Lifetime,
        Func<CancellationToken, Task> Execute)
    {
        internal TaskCompletionSource Completion { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
    }

    private Job? active;
    private Job? pending;
    private CancellationTokenSource? cancellation;

    internal bool IsBusy => pending != null || cancellation is { IsCancellationRequested: false };

    internal bool Matches(ReviewAnalysisCardViewModel slot, ReviewLinkedWindow range) =>
        (pending ?? active)?.Key is { } key && key.Slot == slot && key.Range == range;

    internal void Cancel()
    {
        pending?.Completion.TrySetResult();
        pending = null;
        cancellation?.Cancel();
    }

    internal Task Schedule(Key key, bool force, bool debounce, CancellationToken lifetime,
        Func<CancellationToken, Task> execute)
    {
        var current = pending ?? (IsBusy ? active : null);
        if (current?.Key == key && !force && (debounce || !current.Debounce))
            return current.Completion.Task;

        key.Slot.ClearComputedWindowRange();
        key.Slot.ClearDispatchFailure();
        var next = new Job(key, debounce, lifetime, execute);
        if (active is null)
            _ = RunAsync(next);
        else
        {
            pending?.Completion.TrySetResult();
            pending = next;
            // Install pending before cancellation: a client can complete synchronously.
            cancellation?.Cancel();
        }
        return next.Completion.Task;
    }

    private async Task RunAsync(Job job)
    {
        active = job;
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(job.Lifetime, job.Key.ExternalToken);
        cancellation = cts;
        var slot = job.Key.Slot;
        try
        {
            if (!slot.IsClosed && !cts.IsCancellationRequested)
            {
                slot.RequestedRange = job.Key.Range;
                slot.RequestedInputs = job.Key.Inputs;
                await job.Execute(cts.Token);
                if (!cts.IsCancellationRequested && !slot.IsClosed && !slot.HasComputedWindowRange && !slot.DispatchFailed)
                    slot.ReportDispatchFailure(slot.AnalysisPreparationText);
            }
        }
        catch (OperationCanceledException) when (cts.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (!cts.IsCancellationRequested && !slot.IsClosed)
                slot.ReportDispatchFailure(ex);
        }
        finally
        {
            active = null;
            cancellation = null;
            var next = pending;
            pending = null;
            if (next != null) _ = RunAsync(next);
            job.Completion.TrySetResult();
        }
    }
}

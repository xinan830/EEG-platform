using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface ISleepStagingClient
{
    Task<SleepStagingOptionsResponse> GetSleepStagingOptionsAsync(
        string recordingId,
        string? montageId = null,
        CancellationToken cancellationToken = default);

    Task<SleepStagingResponse> ComputeSleepStagingAsync(
        string recordingId,
        SleepStagingRequest request,
        CancellationToken cancellationToken = default);
}

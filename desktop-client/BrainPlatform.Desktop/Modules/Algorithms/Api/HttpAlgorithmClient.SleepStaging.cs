using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : ISleepStagingClient
{
    private static readonly TimeSpan SleepStagingTimeout = TimeSpan.FromMinutes(3);

    public Task<SleepStagingOptionsResponse> GetSleepStagingOptionsAsync(
        string recordingId,
        string? montageId = null,
        CancellationToken cancellationToken = default)
    {
        var path = $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/sleep-staging/options";
        if (!string.IsNullOrWhiteSpace(montageId))
            path += $"?montage_id={Uri.EscapeDataString(montageId)}";
        return SendAsync<SleepStagingOptionsResponse>(HttpMethod.Get, path, null, cancellationToken);
    }

    public async Task<SleepStagingResponse> ComputeSleepStagingAsync(
        string recordingId,
        SleepStagingRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeoutCts.CancelAfter(SleepStagingTimeout);
        return await SendAsync<SleepStagingResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/sleep-staging",
            request,
            timeoutCts.Token).ConfigureAwait(false);
    }

    public async Task<SleepMicrostructureResponse> ComputeSleepMicrostructureAsync(
        string recordingId,
        SleepMicrostructureRequest request,
        CancellationToken cancellationToken = default)
    {
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeoutCts.CancelAfter(SleepStagingTimeout);
        return await SendAsync<SleepMicrostructureResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/sleep-microstructure",
            request, timeoutCts.Token).ConfigureAwait(false);
    }
}

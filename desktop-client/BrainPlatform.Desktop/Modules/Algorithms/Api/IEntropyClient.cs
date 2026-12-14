using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IEntropyClient
{
    Task<EntropyAnalyzeResponse> ComputeEntropyAsync(
        string recordingId,
        EntropyAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}

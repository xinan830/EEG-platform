using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IPacClient
{
    Task<PacAnalyzeResponse> ComputePacAsync(
        string recordingId,
        PacAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}

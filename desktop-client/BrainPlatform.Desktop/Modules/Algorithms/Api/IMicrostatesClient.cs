using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IMicrostatesClient
{
    Task<MicrostatesAnalyzeResponse> ComputeMicrostatesAsync(
        string recordingId,
        MicrostatesAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}

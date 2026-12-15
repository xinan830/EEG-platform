using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IGaussianHmmClient
{
    Task<GaussianHmmAnalyzeResponse> AnalyzeGaussianHmmAsync(
        string recordingId,
        GaussianHmmAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}

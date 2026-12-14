using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface ISpecparamClient
{
    Task<SpecparamAnalyzeResponse> ComputeSpecparamAsync(
        string recordingId,
        SpecparamAnalyzeRequest request,
        CancellationToken cancellationToken = default);
}

using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface ISourceLocalizationClient
{
    Task<SourceLocalizationGateResponse> GetSourceLocalizationStatusAsync(
        bool forceRefresh = false,
        CancellationToken cancellationToken = default);

    Task<SourceLocalizationResponse> AnalyzeSourceLocalizationAsync(
        string recordingId,
        SourceLocalizationRequest request,
        CancellationToken cancellationToken = default);
}

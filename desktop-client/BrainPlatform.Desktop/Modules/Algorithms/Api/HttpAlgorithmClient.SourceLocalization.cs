using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : ISourceLocalizationClient
{
    public Task<SourceLocalizationGateResponse> GetSourceLocalizationStatusAsync(
        bool forceRefresh = false,
        CancellationToken cancellationToken = default)
    {
        var query = forceRefresh ? "true" : "false";
        return SendAsync<SourceLocalizationGateResponse>(
            HttpMethod.Get,
            $"api/source-localization/status?force_refresh={query}",
            null,
            cancellationToken);
    }

    public Task<SourceLocalizationResponse> AnalyzeSourceLocalizationAsync(
        string recordingId,
        SourceLocalizationRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SourceLocalizationResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/source-localization/analyze",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

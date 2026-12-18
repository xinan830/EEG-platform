using System.Net.Http;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IIndividualSourceClient
{
    Task<JsonElement> RegisterMriAsync(JsonElement grid, CancellationToken token) =>
        throw new NotSupportedException();
    Task<IndividualSourceResponse> AnalyzeIndividualAsync(
        string recordingId, IndividualSourceRequest request, CancellationToken cancellationToken);
}

public sealed partial class HttpAlgorithmClient : ISourceLocalizationClient, IIndividualSourceClient
{
    public Task<JsonElement> RegisterMriAsync(JsonElement grid, CancellationToken token)
    {
        if (httpClient.BaseAddress?.IsLoopback != true)
            throw new InvalidOperationException("影像配准仅限本机服务。");
        return SendAsync<JsonElement>(HttpMethod.Post, "api/source-localization/register-mri",
            grid, token, TimeSpan.FromMinutes(2));
    }

    public Task<IndividualSourceResponse> AnalyzeIndividualAsync(
        string recordingId, IndividualSourceRequest request, CancellationToken cancellationToken) =>
        SendAsync<IndividualSourceResponse>(HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/source-localization/individual",
            request, cancellationToken, TimeSpan.FromMinutes(5));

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

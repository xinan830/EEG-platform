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

    public async Task<SourceLocalizationResponse> AnalyzeSourceLocalizationAsync(
        string recordingId,
        SourceLocalizationRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        var result = await SendAsync<SourceLocalizationResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/source-localization/analyze?compact_summary=true",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3)).ConfigureAwait(false);
        if (!result.Available || result.SummaryValuesF32B64 is not null) return result;
        var active = result.SummaryMode switch
        {
            "rms" => result.SummaryRmsValuesF32B64,
            "mean" => result.SummaryMeanValuesF32B64,
            _ => null
        };
        return result with { SummaryValuesF32B64 = active };
    }
}

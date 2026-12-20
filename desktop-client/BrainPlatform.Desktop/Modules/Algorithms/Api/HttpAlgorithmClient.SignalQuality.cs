using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface ISignalQualityClient
{
    Task<SignalQualityDictionaryResponse> GetSignalQualityDictionaryAsync(CancellationToken cancellationToken = default);

    Task<SignalQualityAssessResponse> AssessSignalQualityAsync(
        string recordingId,
        SignalQualityAssessRequest request,
        CancellationToken cancellationToken = default);
}

public sealed partial class HttpAlgorithmClient : ISignalQualityClient
{
    public Task<SignalQualityDictionaryResponse> GetSignalQualityDictionaryAsync(CancellationToken cancellationToken = default) =>
        SendAsync<SignalQualityDictionaryResponse>(
            HttpMethod.Get,
            "api/signal-quality/dictionary?include_versions=true",
            null,
            cancellationToken,
            TimeSpan.FromSeconds(30));

    public Task<SignalQualityAssessResponse> AssessSignalQualityAsync(
        string recordingId,
        SignalQualityAssessRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SignalQualityAssessResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/signal-quality/assess",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(2));
    }
}

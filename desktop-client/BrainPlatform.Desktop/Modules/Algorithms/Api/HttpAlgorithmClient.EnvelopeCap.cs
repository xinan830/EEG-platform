using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IEnvelopeCapClient
{
    public Task<EnvelopeCapAnalyzeResponse> AnalyzeEnvelopeCapAsync(
        string recordingId,
        EnvelopeCapAnalyzeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<EnvelopeCapAnalyzeResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/envelope-cap/analyze",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IGaussianHmmClient
{
    public Task<GaussianHmmAnalyzeResponse> AnalyzeGaussianHmmAsync(
        string recordingId,
        GaussianHmmAnalyzeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<GaussianHmmAnalyzeResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/gaussian-hmm/analyze",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

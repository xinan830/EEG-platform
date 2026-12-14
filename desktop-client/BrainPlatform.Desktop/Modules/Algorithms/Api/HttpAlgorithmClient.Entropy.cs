using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IEntropyClient
{
    public Task<EntropyAnalyzeResponse> ComputeEntropyAsync(
        string recordingId,
        EntropyAnalyzeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<EntropyAnalyzeResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/entropy/analyze",
            request,
            cancellationToken);
    }
}

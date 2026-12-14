using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IPacClient
{
    public Task<PacAnalyzeResponse> ComputePacAsync(
        string recordingId,
        PacAnalyzeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<PacAnalyzeResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/pac/analyze",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(2));
    }
}

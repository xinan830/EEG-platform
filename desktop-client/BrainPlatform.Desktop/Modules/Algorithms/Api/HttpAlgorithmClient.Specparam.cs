using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : ISpecparamClient
{
    public Task<SpecparamAnalyzeResponse> ComputeSpecparamAsync(
        string recordingId,
        SpecparamAnalyzeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<SpecparamAnalyzeResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/specparam/analyze",
            request,
            cancellationToken);
    }
}

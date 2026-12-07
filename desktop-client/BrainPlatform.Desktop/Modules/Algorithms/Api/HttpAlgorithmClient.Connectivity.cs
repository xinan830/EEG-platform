using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IConnectivityClient
{
    public Task<ConnectivityWindowResponse> ComputeConnectivityWindowAsync(
        string recordingId,
        ConnectivityWindowRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<ConnectivityWindowResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/connectivity/window",
            request,
            cancellationToken);
    }
}

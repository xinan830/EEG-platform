using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IDynamicConnectivityClient
{
    public Task<DynamicConnectivityStatesResponse> ComputeDynamicConnectivityStatesAsync(
        string recordingId,
        DynamicConnectivityStatesRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<DynamicConnectivityStatesResponse>(
            HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/connectivity/states",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

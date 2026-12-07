using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IConnectivityClient
{
    Task<ConnectivityWindowResponse> ComputeConnectivityWindowAsync(
        string recordingId,
        ConnectivityWindowRequest request,
        CancellationToken cancellationToken = default);
}

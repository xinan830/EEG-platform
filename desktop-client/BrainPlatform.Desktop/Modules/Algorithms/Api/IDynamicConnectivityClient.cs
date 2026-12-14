using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IDynamicConnectivityClient
{
    Task<DynamicConnectivityStatesResponse> ComputeDynamicConnectivityStatesAsync(
        string recordingId,
        DynamicConnectivityStatesRequest request,
        CancellationToken cancellationToken = default);
}

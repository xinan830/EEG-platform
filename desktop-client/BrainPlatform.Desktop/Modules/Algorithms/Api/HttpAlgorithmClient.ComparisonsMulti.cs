using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IMultiWindowComparisonClient
{
    Task<MultiWindowComparisonResponse> ComputeMultiWindowComparisonAsync(
        MultiWindowComparisonComputeRequest request,
        CancellationToken cancellationToken = default);
}

public sealed partial class HttpAlgorithmClient : IMultiWindowComparisonClient
{
    public async Task<MultiWindowComparisonResponse> ComputeMultiWindowComparisonAsync(
        MultiWindowComparisonComputeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        var preview = await SendAsync<MultiWindowComparisonResponse>(
            HttpMethod.Post, "api/analysis/comparisons/multi-window/preview",
            request with { PreviewDigest = null }, cancellationToken, TimeSpan.FromMinutes(1));
        cancellationToken.ThrowIfCancellationRequested();
        return await SendAsync<MultiWindowComparisonResponse>(
            HttpMethod.Post,
            "api/analysis/comparisons/multi-window/compute",
            request with { PreviewDigest = preview.PreviewDigest },
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

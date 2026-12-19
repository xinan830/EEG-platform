using System.Net.Http;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IComparisonClient
{
    Task<ComparisonPreviewResponse> PreviewComparisonAsync(
        ComparisonPreviewRequest request,
        CancellationToken cancellationToken = default);

    Task<ComparisonComputeResponse> ComputeComparisonAsync(
        ComparisonComputeRequest request,
        CancellationToken cancellationToken = default);
}

public sealed partial class HttpAlgorithmClient : IComparisonClient
{
    public Task<ComparisonPreviewResponse> PreviewComparisonAsync(
        ComparisonPreviewRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<ComparisonPreviewResponse>(
            HttpMethod.Post,
            "api/analysis/comparisons/preview",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(1));
    }

    public Task<ComparisonComputeResponse> ComputeComparisonAsync(
        ComparisonComputeRequest request,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(request);
        return SendAsync<ComparisonComputeResponse>(
            HttpMethod.Post,
            "api/analysis/comparisons/compute",
            request,
            cancellationToken,
            TimeSpan.FromMinutes(3));
    }
}

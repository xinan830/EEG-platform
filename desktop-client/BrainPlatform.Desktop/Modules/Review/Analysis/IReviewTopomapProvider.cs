using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Analysis;

internal interface IReviewTopomapProvider
{
    Task<TopomapResponse> LoadTopomapAsync(WindowPreviewResponse window,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds);

    Task<TopomapResponse> LoadSummaryTopomapAsync(string runId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
        throw new NotSupportedException("当前算法不支持整段汇总地形图。");
}

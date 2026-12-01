using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public interface IAlgorithmClient
{
    Task<IapfFitResponse> GetIapfFitAsync(string runId, double? cursorSeconds, CancellationToken token) =>
        throw new NotSupportedException("当前客户端不支持 IAPF 拟合诊断。");
    Task<TnkWorkbenchSummary> GetTnkWorkbenchSummaryAsync(string runId, double cursorSeconds, CancellationToken token) =>
        throw new NotSupportedException("当前客户端不支持 TNK 状态统计。");
    Task<BrainPlatform.Desktop.Shared.Waveform.SignalPreviewResponse> GetSignalPreviewAsync(
        string recordingId, BrainPlatform.Desktop.Shared.Waveform.SignalPreviewRequest request, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前客户端不支持波形预览。");
    Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken cancellationToken);

    Task<AnalysisRunResponse> CreateRunAsync(
        AnalysisRunRequest request,
        CancellationToken cancellationToken);

    Task<AnalysisRunResponse> EnsureRunAsync(
        AnalysisRunRequest request,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持结果复用入口。");

    Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken cancellationToken);

    Task<AnalysisRunResponse> CancelRunAsync(string runId, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持取消分析。");

    Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(string runId, CancellationToken cancellationToken);

    Task<StructuredPreviewResponse> GetStructuredPreviewAsync(
        string runId,
        int maxCells,
        CancellationToken cancellationToken);

    Task<StructuredPreviewPage> GetStructuredPreviewPageAsync(
        string runId, int startWindow, int maxCells, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持分页结果读取。");

    Task<WindowPreviewResponse> GetWindowPreviewAsync(
        string runId,
        long? cursorSample,
        double? cursorSeconds,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持结果窗口读取。");

    Task<PsdRunSummaryResponse> GetPsdSummaryAsync(
        string runId,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持 PSD 全段汇总读取。");

    Task<TopomapResponse> GetRunTopomapAsync(string runId, long cursorSample,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
        throw new NotSupportedException("当前算法客户端不支持运行地形图。");

    Task<TopomapResponse> GetRunSummaryTopomapAsync(string runId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
        throw new NotSupportedException("当前算法客户端不支持整段汇总地形图。");

    Task<TopomapResponse> GetDynamicTopomapAsync(string windowId, string? projectId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
        throw new NotSupportedException("当前算法客户端不支持按需地形图。");

    Task<ResultScalarsResponse> GetDynamicScalarValuesAsync(string windowId, string? projectId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds) =>
        throw new NotSupportedException("当前算法客户端不支持窗口标量读取。");

    Task<CustomFrequencyBinsResponse> GetCustomFrequencyBinsAsync(
        CustomFrequencyWindowPairRequest request, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持自定义频率投影。");

    Task<CustomFrequencyRangeResponse> GetCustomFrequencyRangeAsync(
        CustomFrequencyRangeRequest request, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持自定义频率范围投影。");

    Task<Topomap3DLocationResponse> ResolveTopomap3DLocationsAsync(
        Topomap3DLocationRequest request, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持三维电极位置解析。");

    Task<DynamicWindowResponse> EnsureDynamicWindowAsync(
        DynamicWindowRequest request,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持按需动态窗口。");

    Task<TnkPlaybackEventBatchResponse> GetTnkPlaybackEventsAsync(
        string deliveryId, long afterSequence, string? projectId, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持 TNK 逐窗回放事件。");

    Task CloseTnkPlaybackEventsAsync(string deliveryId, string? projectId, CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持关闭 TNK 逐窗回放事件。");

    Task<DynamicWindowResponse> GetDynamicWindowAsync(
        string windowId,
        string? projectId,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持按需动态窗口。");

    Task<DynamicSubscriptionResponse> SubscribeDynamicWindowAsync(
        string windowId,
        string requestId,
        string? projectId,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持按需动态窗口订阅。");

    Task<DynamicSubscriptionResponse> CancelDynamicSubscriptionAsync(
        string subscriptionId,
        string? projectId,
        CancellationToken cancellationToken) =>
        throw new NotSupportedException("当前算法客户端不支持按需动态窗口订阅。");
}

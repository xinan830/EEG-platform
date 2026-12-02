using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;

namespace BrainPlatform.Desktop.Modules.Acquisition.Runtime;

public sealed partial class ConfiguredAcquisitionRuntime : IFaaPeriodClient
{
    private HttpLiveSampleAccessBridge RequirePeriodBridge(Guid session)
    {
        ObjectDisposedException.ThrowIf(disposed, this);
        if (State.SessionId != session || State.State is not (AcquisitionState.Previewing or AcquisitionState.Recording or AcquisitionState.Paused))
            throw new AcquisitionUnavailableException("FAA 时段所属采集会话已结束。");
        return liveSampleAccessBridge ?? throw new AcquisitionUnavailableException("后端实时分析服务未配置。");
    }

    public Task<FaaPeriodResult> StartFaaPeriodAsync(Guid session, string periodId, string label, string scope, CancellationToken cancellationToken) =>
        RequirePeriodBridge(session).StartFaaPeriodAsync(session, periodId, label, scope, cancellationToken);
    public Task<FaaPeriodResult> FinishFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        RequirePeriodBridge(session).FinishFaaPeriodAsync(session, periodId, cancellationToken);
    public Task<FaaPeriodResult> GetFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        RequirePeriodBridge(session).GetFaaPeriodAsync(session, periodId, cancellationToken);
    public Task CancelFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        liveSampleAccessBridge?.CancelFaaPeriodAsync(session, periodId, cancellationToken) ?? Task.CompletedTask;
}

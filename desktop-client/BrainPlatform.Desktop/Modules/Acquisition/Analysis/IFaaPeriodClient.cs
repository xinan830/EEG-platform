using BrainPlatform.Desktop.Modules.Acquisition.Contracts;

namespace BrainPlatform.Desktop.Modules.Acquisition.Analysis;

/// <summary>Controls explicit sample-bound FAA reports; unsupported backends fail visibly.</summary>
public interface IFaaPeriodClient
{
    Task<FaaPeriodResult> StartFaaPeriodAsync(Guid session, string periodId, string label, string scope, CancellationToken cancellationToken) =>
        Task.FromException<FaaPeriodResult>(new NotSupportedException("当前后端不支持 FAA 时段报告。"));
    Task<FaaPeriodResult> FinishFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        Task.FromException<FaaPeriodResult>(new NotSupportedException("当前后端不支持 FAA 时段报告。"));
    Task<FaaPeriodResult> GetFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        Task.FromException<FaaPeriodResult>(new NotSupportedException("当前后端不支持 FAA 时段报告。"));
    Task CancelFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) => Task.CompletedTask;
}

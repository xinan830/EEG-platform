using System.Net.Http;
using System.Net.Http.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;

namespace BrainPlatform.Desktop.Modules.Acquisition.Analysis;

/// <summary>Serializes report controls with sample publication, using acknowledged exclusive boundaries.</summary>
public sealed partial class HttpLiveSampleAccessBridge
{
    private long? acknowledgedEndSample;
    private (Guid Session, string Id, long Revision, long Boundary)? finishAttempt;
    private static string PeriodPath(Guid session, string? periodId = null) =>
        $"api/live-recordings/sessions/{session:N}/faa-periods" + (periodId is null ? "" : $"/{Uri.EscapeDataString(periodId)}");

    public Task<FaaPeriodResult> StartFaaPeriodAsync(Guid session, string periodId, string label, string scope, CancellationToken cancellationToken) =>
        PeriodOperationAsync(session, periodId, async (revision, boundary) => await httpClient.PostAsJsonAsync(PeriodPath(session),
            new { schema_version = "faa-period-start-v1", period_id = periodId, label, source_scope = scope,
                start_sample = boundary, montage_revision = revision, discard_s = 12d, notch_hz = 50d }, cancellationToken), cancellationToken);

    public Task<FaaPeriodResult> FinishFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        PeriodOperationAsync(session, periodId, async (revision, boundary) =>
        {
            // A lost response must retry the original boundary even as sampling continues.
            if (finishAttempt is not { } previous || previous.Session != session || previous.Id != periodId)
                finishAttempt = (session, periodId, revision, boundary);
            var attempt = finishAttempt.Value;
            var response = await httpClient.PostAsJsonAsync(PeriodPath(session, periodId) + "/finish",
                new { schema_version = "faa-period-finish-v1", end_sample = attempt.Boundary, montage_revision = attempt.Revision }, cancellationToken);
            if (response.StatusCode == System.Net.HttpStatusCode.UnprocessableEntity) finishAttempt = null;
            return response;
        }, cancellationToken);

    public Task<FaaPeriodResult> GetFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken) =>
        PeriodOperationAsync(session, periodId, (_, _) => httpClient.GetAsync(PeriodPath(session, periodId), cancellationToken), cancellationToken);

    private async Task<FaaPeriodResult> PeriodOperationAsync(Guid session, string periodId,
        Func<long, long, Task<HttpResponseMessage>> send, CancellationToken cancellationToken)
    {
        await operations.WaitAsync(cancellationToken);
        try
        {
            ObjectDisposedException.ThrowIf(disposed, this);
            if (activeSession != session || acknowledgedEndSample is not { } boundary ||
                (pendingMontage is { } pending && pending.Revision != activeMontage?.Revision))
                throw new InvalidOperationException("FAA_PERIOD_SOURCE_NOT_READY: 请等待当前导联的样本同步完成。");
            var revision = activeMontage?.Revision ?? 0;
            using var response = await send(revision, boundary);
            if (!response.IsSuccessStatusCode)
            {
                var failure = await response.Content.ReadFromJsonAsync<PeriodError>(cancellationToken: cancellationToken);
                throw new InvalidOperationException($"{failure?.Code ?? "FAA_PERIOD_REQUEST_FAILED"}：{failure?.Message ?? "时段请求失败。"}");
            }
            var result = await response.Content.ReadFromJsonAsync<FaaPeriodResult>(FaaPeriodResult.JsonOptions, cancellationToken)
                ?? throw new InvalidOperationException("FAA_PERIOD_RESULT_INVALID: 时段应答为空。");
            result.Validate(session, periodId, revision);
            return result;
        }
        finally { operations.Release(); }
    }

    public async Task CancelFaaPeriodAsync(Guid session, string periodId, CancellationToken cancellationToken)
    {
        await operations.WaitAsync(cancellationToken);
        try
        {
            if (disposed || activeSession != session) return;
            if (finishAttempt is { } previous && previous.Id == periodId) finishAttempt = null;
            using var response = await httpClient.DeleteAsync(PeriodPath(session, periodId), cancellationToken);
            response.EnsureSuccessStatusCode();
        }
        finally { operations.Release(); }
    }

    private sealed record PeriodError(string Code, string Message);
}

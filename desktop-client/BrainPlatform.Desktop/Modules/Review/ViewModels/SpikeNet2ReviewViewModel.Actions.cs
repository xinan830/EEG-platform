using System.Globalization;
using System.Net;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.ViewModels;

public sealed partial class SpikeNet2ReviewViewModel
{
    public async Task LoadRecordingAsync(
        ISpikeNet2IedClient? iedClient, string? newRecordingId, CancellationToken cancellationToken = default)
    {
        var gen = Interlocked.Increment(ref generation);
        StopPolling();
        client = iedClient;
        recordingId = newRecordingId;
        ResetRunData();
        NeedsReference = ReferenceConfirmed = false;
        IsEligible = false;
        TotalDurationSeconds = 0;
        ErrorMessage = "";
        LastActionMessage = "";
        EligibilityIssues.Clear();

        if (iedClient is null || string.IsNullOrWhiteSpace(newRecordingId))
        {
            IsEligible = false;
            EligibilityStatusText = "当前未连接 SpikeNet2 后端服务或无活动录音。";
            ModelBadgeText = "未连接";
            return;
        }

        try
        {
            var elig = await iedClient.GetSpikeNet2EligibilityAsync(newRecordingId, runSelfTest: true, cancellationToken);
            if (!IsCurrentGeneration(gen)) return;
            ApplyEligibility(elig);

            var runs = await iedClient.ListSpikeNet2RunsAsync(newRecordingId, cancellationToken);
            if (!IsCurrentGeneration(gen)) return;
            var latestActive = runs.FirstOrDefault(r => r.Status is "queued" or "running");
            var latestCompleted = runs.FirstOrDefault(r => r.Status == "completed");
            if (latestActive is not null)
            {
                ApplyRun(latestActive);
                StartPollingLoop(gen, newRecordingId, latestActive.RunId);
            }
            else if (latestCompleted is not null)
            {
                ApplyRun(latestCompleted);
                await LoadCompletedRunDataAsync(gen, iedClient, newRecordingId, latestCompleted.RunId, null, cancellationToken);
            }
            else
            {
                RunStatusText = IsEligible ? "就绪（点击「开始扫描」执行）" : "当前录音或模型不满足扫描条件。";
            }
        }
        catch (OperationCanceledException) { }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen))
            {
                ErrorMessage = ex.Message;
                EligibilityStatusText = $"资格检查失败：{ex.Message}";
            }
        }
    }

    public async Task RefreshCurrentStateAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId)) return;
        if (CurrentRun is { Status: "completed" } run)
        {
            var gen = Volatile.Read(ref generation);
            await LoadCompletedRunDataAsync(gen, client, recordingId, run.RunId, CurrentVersion?.VersionId, CancellationToken.None);
            if (IsCurrentGeneration(gen) && WindowScores.Count > 0) LastActionMessage = "已刷新当前扫描结果与审核状态。";
            return;
        }
        await LoadRecordingAsync(client, recordingId);
    }

    public async Task StartScanAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || !CanStartScan) return;
        ErrorMessage = "";
        double? startS = ParseOptionalSeconds(ScanStartSecondsText, "起点");
        double? endS = ParseOptionalSeconds(ScanEndSecondsText, "终点");
        if (ErrorMessage.Length > 0) return;

        var gen = Interlocked.Increment(ref generation);
        StopPolling();
        ResetRunData();
        IsScanning = true;
        var recId = recordingId;
        var activeClient = client;
        LastActionMessage = "";
        try
        {
            var started = await activeClient.StartSpikeNet2RunAsync(recId, new SpikeNet2CreateRunRequest(startS, endS, NeedsReference && ReferenceConfirmed));
            if (!IsCurrentGeneration(gen)) return;
            ApplyRun(started);
            if (started.Status == "completed")
                await LoadCompletedRunDataAsync(gen, activeClient, recId, started.RunId, null, CancellationToken.None);
            else if (started.Status is "queued" or "running")
                StartPollingLoop(gen, recId, started.RunId);
        }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen))
            {
                ErrorMessage = ex.Message;
                IsScanning = false;
                RunStatusText = $"启动扫描失败：{ex.Message}";
            }
        }
    }

    public async Task CancelScanAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || CurrentRun is null) return;
        var gen = Interlocked.Increment(ref generation);
        StopPolling();
        try
        {
            var cancelled = await client.CancelSpikeNet2RunAsync(recordingId, CurrentRun.RunId);
            if (IsCurrentGeneration(gen))
            {
                ApplyRun(cancelled);
                if (cancelled.Status == "completed") await RefreshCurrentStateAsync();
                else LastActionMessage = "已取消扫描任务。";
            }
        }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen)) { IsScanning = false; ErrorMessage = $"取消失败：{ex.Message}"; }
        }
    }

    public async Task ApplyDisplayFilterAsync()
    {
        Page = 1;
        await LoadCandidatesPageAsync();
    }

    public async Task PreviousPageAsync()
    {
        if (Page <= 1) return;
        Page--;
        await LoadCandidatesPageAsync();
    }

    public async Task NextPageAsync()
    {
        if (Page * PageSize >= FilteredCandidatesCount) return;
        Page++;
        await LoadCandidatesPageAsync();
    }

    public async Task RebuildCandidatesAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || CurrentRun is not { Status: "completed" } run) return;
        if (!double.TryParse(RebuildThresholdText, NumberStyles.Float, CultureInfo.InvariantCulture, out var thr) || thr is < 0.0 or > 1.0)
        {
            ErrorMessage = "生成阈值必须在 0.0 到 1.0 之间。";
            return;
        }
        if (!double.TryParse(RebuildMergeGapText, NumberStyles.Float, CultureInfo.InvariantCulture, out var gap) || gap is < 0.0 or > 30.0)
        {
            ErrorMessage = "合并间隔必须在 0.0 到 30.0 秒之间。";
            return;
        }
        ErrorMessage = "";
        var gen = Volatile.Read(ref generation);
        try
        {
            var ver = await client.CreateSpikeNet2CandidateVersionAsync(
                recordingId, run.RunId, new SpikeNet2CreateCandidateVersionRequest(thr, gap));
            if (!IsCurrentGeneration(gen)) return;
            Page = 1;
            await LoadCandidatesPageAsync(ver.VersionId);
            LastActionMessage = $"已生成新候选版本（未重跑模型推理，阈值 {thr:F2} / 间隔 {gap:F2} s）。";
        }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen)) ErrorMessage = $"重建候选失败：{ex.Message}";
        }
    }

    public async Task SaveReviewAsync(string status)
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || SelectedCandidate is not { } ev) return;
        var gen = Volatile.Read(ref generation);
        ErrorMessage = "";
        try
        {
            var rev = await client.PatchSpikeNet2ReviewAsync(
                recordingId, ev.EventId,
                new SpikeNet2ReviewPatchRequest(ev.ReviewRevision, status, string.IsNullOrWhiteSpace(NoteDraft) ? null : NoteDraft.Trim()));
            if (!IsCurrentGeneration(gen)) return;
            LastActionMessage = $"已保存审核：{TranslateStatus(rev.Status)}（rev {rev.Revision}）。";
            await LoadCandidatesPageAsync(CurrentVersion?.VersionId, preserveEventId: ev.EventId);
        }
        catch (AlgorithmApiException ex) when (ex.StatusCode == HttpStatusCode.Conflict)
        {
            if (IsCurrentGeneration(gen))
            {
                ErrorMessage = "审核修订号冲突，请刷新后重试。";
                await LoadCandidatesPageAsync(CurrentVersion?.VersionId, preserveEventId: ev.EventId);
            }
        }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen)) ErrorMessage = $"保存审核失败：{ex.Message}";
        }
    }

    public async Task WriteSelectedMarkerAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || SelectedCandidate is not { } ev) return;
        var gen = Volatile.Read(ref generation);
        ErrorMessage = "";
        try
        {
            var res = await client.WriteSpikeNet2EventMarkerAsync(recordingId, ev.EventId);
            if (!IsCurrentGeneration(gen)) return;
            LastActionMessage = res.Deduplicated
                ? $"波形标注已存在（已去重）：{res.Label} @ {FormatTimeMs(res.TimeSeconds)}"
                : $"已写入波形标注：{res.Label} @ {FormatTimeMs(res.TimeSeconds)}";
        }
        catch (Exception ex)
        {
            if (IsCurrentGeneration(gen)) ErrorMessage = $"写入标注失败：{ex.Message}";
        }
    }

    public async Task<string?> ExportJsonAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || CurrentRun?.Status != "completed" || CurrentVersion is null) return null;
        var version = CurrentVersion;
        var payload = await client.ExportSpikeNet2JsonAsync(
            recordingId, CurrentRun.RunId, CurrentVersion?.VersionId, DisplayMinScore, IncludeFreeNotesInExport);
        if (version != CurrentVersion) return null;
        LastActionMessage = $"已生成 JSON 导出（{payload.FilteredCount}/{payload.TotalCandidates} 条，脱敏={(!payload.Metadata.IncludePathsOrIdentity)}）。";
        return JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true });
    }

    public async Task<string?> ExportCsvAsync()
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || CurrentRun?.Status != "completed" || CurrentVersion is null) return null;
        var version = CurrentVersion;
        var csv = await client.ExportSpikeNet2CsvAsync(
            recordingId, CurrentRun.RunId, CurrentVersion?.VersionId, DisplayMinScore, IncludeFreeNotesInExport);
        if (version != CurrentVersion) return null;
        LastActionMessage = $"已生成 CSV 导出（含自由备注={IncludeFreeNotesInExport}）。";
        return csv;
    }

    private void StartPollingLoop(long gen, string recId, string runId)
    {
        StopPolling();
        var cts = new CancellationTokenSource();
        pollCts = cts;
        _ = PollAsync();
        async Task PollAsync()
        {
            try
            {
                while (!cts.IsCancellationRequested && IsCurrentGeneration(gen) && client is { } activeClient)
                {
                    await Task.Delay(PollInterval, cts.Token);
                    var run = await activeClient.GetSpikeNet2RunAsync(recId, runId, cts.Token);
                    if (!IsCurrentGeneration(gen)) return;
                    if (run.Status == "completed")
                    {
                        ProgressValue = 1.0;
                        RunStatusText = "正在加载逐窗分数与候选列表…";
                        await LoadCompletedRunDataAsync(gen, activeClient, recId, runId, null, cts.Token);
                        if (!IsCurrentGeneration(gen)) return;
                        ApplyRun(run);
                        return;
                    }
                    ApplyRun(run);
                    if (run.Status is "failed" or "cancelled") return;
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception ex)
            {
                if (IsCurrentGeneration(gen)) { IsScanning = false; ErrorMessage = $"进度轮询失败：{ex.Message}"; }
            }
        }
    }

    private async Task LoadCompletedRunDataAsync(
        long gen, ISpikeNet2IedClient activeClient, string recId, string runId, string? versionId, CancellationToken ct)
    {
        await LoadCandidatesPageAsync(versionId, ct: ct);
        var scores = new List<SpikeNet2WindowScoreDto>();
        try
        {
            while (IsCurrentGeneration(gen) && CurrentRun?.RunId == runId)
            {
                var part = await activeClient.GetSpikeNet2ScoresAsync(recId, runId,
                    offset: scores.Count, limit: 5000, cancellationToken: ct);
                if (!IsCurrentGeneration(gen) || CurrentRun?.RunId != runId) return;
                scores.AddRange(part);
                if (part.Count < 5000) break;
            }
            if (IsCurrentGeneration(gen) && CurrentRun?.RunId == runId) WindowScores = scores;
        }
        catch (AlgorithmApiException ex) when (ex.Code == "SPIKENET2_SCORE_CACHE_MISSING")
        {
            if (!IsCurrentGeneration(gen)) return;
            WindowScores = [];
            LastActionMessage = "逐窗缓存已清理，历史审核和导出仍可用。重新扫描可恢复趋势。";
        }
    }

    private async Task LoadCandidatesPageAsync(string? versionId = null, string? preserveEventId = null, CancellationToken ct = default)
    {
        if (client is null || string.IsNullOrWhiteSpace(recordingId) || CurrentRun is null) return;
        var gen = Volatile.Read(ref generation);
        var request = Interlocked.Increment(ref pageRequest);
        var resp = await client.GetSpikeNet2CandidatesAsync(
            recordingId, CurrentRun.RunId, versionId ?? CurrentVersion?.VersionId,
            DisplayMinScore, ReviewStatusFilter, Page, PageSize, ct);
        if (!IsCurrentGeneration(gen) || request != pageRequest || ct.IsCancellationRequested) return;

        CurrentVersion = resp.Version;
        TotalCandidatesCount = resp.TotalCandidates;
        FilteredCandidatesCount = resp.FilteredCount;
        ConfirmedCount = resp.Version.ConfirmedCount;
        ExcludedCount = resp.Version.ExcludedCount;
        CandidateDensityText = resp.Version.CandidateDensityPerMinute.HasValue
            ? $"{resp.Version.CandidateDensityPerMinute.Value:F2} 次/分" : "不可用";
        ConfirmedDensityText = resp.Version.ConfirmedDensityPerMinute.HasValue
            ? $"{resp.Version.ConfirmedDensityPerMinute.Value:F2} 次/分" : "不可用";

        var oldId = preserveEventId ?? SelectedCandidate?.EventId;
        Candidates.Clear();
        foreach (var item in resp.Items) Candidates.Add(item);
        selectedCandidate = oldId is null ? null : Candidates.FirstOrDefault(c => c.EventId == oldId);
        noteDraft = selectedCandidate?.Note ?? string.Empty;
        RaisePropertyChanged(nameof(SelectedCandidate));
        RaisePropertyChanged(nameof(NoteDraft));
        RaisePropertyChanged(nameof(SelectedCandidateSummaryText));
        RaiseReviewCommands();
    }

    private void ApplyEligibility(SpikeNet2EligibilityResponse elig)
    {
        TotalDurationSeconds = elig.DurationSeconds;
        NeedsReference = elig.Issues.Any(i => i.Code == "SPIKENET2_CONFIRM_REFERENCE");
        IsEligible = elig.IsEligible || (NeedsReference && elig.Issues.Count == 1 && elig.Model.Available);
        RaiseActionStates();
        ModelBadgeText = elig.Model.Available ? $"模型就绪 ({elig.Model.ModelVersion})" : $"模型不可用 ({elig.Model.Code})";
        EligibilityIssues.Clear();
        foreach (var issue in elig.Issues) EligibilityIssues.Add($"{issue.Code}: {issue.Message}");
        if (!elig.Model.Available) EligibilityIssues.Add($"{elig.Model.Code}: {elig.Model.Message}");
        EligibilityStatusText = NeedsReference ? "请检查采集参考与通道身份" : elig.IsEligible
            ? $"符合契约 · 原始 {elig.SourceSfreqHz:F0} Hz · 时长 {elig.DurationSeconds:F1} s · 已映射 19 导"
            : "不满足扫描条件（请查看下方阻断原因）";
    }

    private void ApplyRun(SpikeNet2RunResponse run)
    {
        CurrentRun = run;
        ProgressValue = Math.Clamp(run.Progress, 0.0, 1.0);
        IsScanning = run.Status is "queued" or "running";
        CoverageSummaryText = run.ValidCoverageSeconds > 0 ? $"{run.ValidCoverageSeconds / 60.0:F2} 分钟 ({run.ValidCoverageSeconds:F1} s)" : "无有效覆盖";
        ExcludedReasonsText = run.ExcludedReasons.Count == 0
            ? ""
            : "排除原因：" + string.Join(" · ", run.ExcludedReasons.Select(kv => $"{kv.Key}={kv.Value}"));
        RunStatusText = run.Status switch
        {
            "queued" => "排队中…",
            "running" => $"正在扫描… {ProgressValue * 100:F0}%",
            "completed" => $"扫描完成 · 有效窗 {run.ValidWindowCount} / 无效窗 {run.InvalidWindowCount}",
            "cancelled" => "已取消（未发布完成缓存）",
            "failed" => $"扫描失败：{run.ErrorCode} {run.ErrorMessage}",
            _ => run.Status,
        };
        if (run.Status == "failed") ErrorMessage = run.ErrorMessage ?? run.ErrorCode ?? "扫描失败";
    }

    private double? ParseOptionalSeconds(string text, string label)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        if (!double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) || !double.IsFinite(value) || value < 0.0)
        {
            ErrorMessage = $"{label}时间格式无效。";
            return null;
        }
        return value;
    }

    private bool IsCurrentGeneration(long gen) => Volatile.Read(ref generation) == gen;
}

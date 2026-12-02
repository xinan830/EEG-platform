using System.Globalization;
using System.Windows.Input;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;

namespace BrainPlatform.Desktop.Modules.Acquisition.ViewModels;

/// <summary>Owns explicit period controls and polling; computes no scientific values.</summary>
public sealed class FaaPeriodViewModel(IFaaPeriodClient client, Guid sessionId) : ObservableObject, IDisposable
{
    private CancellationTokenSource? pending;
    private string? periodId;
    private long generation;
    private bool disposed;
    private bool busy;
    private FaaPeriodResult? result;
    private string statusText = "时段报告独立于滚动趋势；默认丢弃开头 12 秒。";
    private string label = "睁眼";
    private string scope = "preview";

    public IReadOnlyList<string> Labels { get; } = ["睁眼", "静息", "冥想", "评估"];
    public string Label { get => label; set => SetProperty(ref label, value); }
    public string Scope { get => scope; set => SetProperty(ref scope, value); }
    public string StatusText { get => statusText; private set => SetProperty(ref statusText, value); }
    public bool CanStart => !disposed && !busy && result?.State is not ("collecting" or "running");
    public bool CanFinish => !disposed && !busy && result?.State == "collecting";
    public string ReportText => result is null ? "尚无时段报告" :
        $"{result.Label} · {(result.SourceScope == "recording" ? "录制" : "预览")} · " +
        $"{string.Join(" / ", result.Channels)} · {(result.EndSample - result.StartSample) / result.SamplingRateHz:0.###} s · " +
        $"丢弃 {result.DiscardS:0.###} s · 分析 {result.AnalyzedS:0.###} s · 有效 epoch {result.CleanEpochs}/{result.TotalEpochs} · " +
        $"FAA {Number(result.Value)} · F3/F4 Alpha {Number(result.LeftAlphaUv2)}/{Number(result.RightAlphaUv2)} µV²" +
        (result.Truncated ? " · 已达 1800 s 上限" : "");
    public string ProvenanceText => result?.Provenance.ValueKind == System.Text.Json.JsonValueKind.Object
        ? result.Provenance.GetRawText() : "";
    public ICommand StartCommand => new AsyncRelayCommand(StartAsync, OnError);
    public ICommand FinishCommand => new AsyncRelayCommand(FinishAsync, OnError);

    public async Task StartAsync()
    {
        if (!CanStart) return;
        if (!Labels.Contains(Label) || Scope is not ("preview" or "recording"))
            throw new InvalidOperationException("请选择有效的时段标签与数据范围。");
        var (ticket, token) = BeginRequest();
        var id = periodId = Guid.NewGuid().ToString("N");
        busy = true;
        Refresh();
        try
        {
            var response = await client.StartFaaPeriodAsync(sessionId, id, Label, Scope, token);
            if (!IsCurrent(ticket)) { await CancelRemoteAsync(id); return; }
            Apply(response);
            _ = PollAsync(id, ticket, token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { await CancelRemoteAsync(id); }
        catch
        {
            await CancelRemoteAsync(id);
            throw;
        }
        finally { if (IsCurrent(ticket)) { busy = false; Refresh(); } }
    }

    public async Task FinishAsync()
    {
        if (!CanFinish || periodId is not { } id) return;
        var (ticket, token) = BeginRequest();
        busy = true;
        Refresh();
        try
        {
            var response = await client.FinishFaaPeriodAsync(sessionId, id, token);
            if (!IsCurrent(ticket)) return;
            Apply(response);
            _ = PollAsync(id, ticket, token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch
        {
            if (IsCurrent(ticket)) _ = PollAsync(id, ticket, token);
            throw;
        }
        finally { if (IsCurrent(ticket)) { busy = false; Refresh(); } }
    }

    private async Task PollAsync(string id, long ticket, CancellationToken token)
    {
        try
        {
            while (IsCurrent(ticket) && result?.State is "collecting" or "running")
            {
                await Task.Delay(500, token);
                var response = await client.GetFaaPeriodAsync(sessionId, id, token);
                if (IsCurrent(ticket)) Apply(response);
            }
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception exception) { if (IsCurrent(ticket)) OnError(exception); }
    }

    private void Apply(FaaPeriodResult response)
    {
        result = response;
        StatusText = response.State switch
        {
            "collecting" => "正在收集时段；结束后整段计算（至少 23 秒才可能通过默认质量门）",
            "running" => "正在后台计算时段报告",
            "ready" => "时段报告完成；整段零相位预处理后丢弃开头，与滚动趋势分别解读",
            _ => $"{response.FailureCode}：{response.Message ?? "当前时段不可用"}",
        };
        Refresh();
    }

    private (long, CancellationToken) BeginRequest()
    {
        pending?.Cancel();
        pending?.Dispose();
        pending = new CancellationTokenSource();
        return (++generation, pending.Token);
    }

    private bool IsCurrent(long ticket) => !disposed && generation == ticket;
    private void Refresh()
    {
        RaisePropertyChanged(nameof(CanStart));
        RaisePropertyChanged(nameof(CanFinish));
        RaisePropertyChanged(nameof(ReportText));
        RaisePropertyChanged(nameof(ProvenanceText));
    }
    private void OnError(Exception exception)
    {
        StatusText = exception.Message;
        DesktopLog.Warning($"faa_period_failed session={sessionId:N} period={periodId} {exception.Message}");
    }
    private static string Number(double? value) => value?.ToString("0.###", CultureInfo.InvariantCulture) ?? "--";

    private async Task CancelRemoteAsync(string id)
    {
        try { await client.CancelFaaPeriodAsync(sessionId, id, CancellationToken.None); }
        catch (Exception exception) { DesktopLog.Warning($"faa_period_cancel_failed session={sessionId:N} period={id} {exception.Message}"); }
    }

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        ++generation;
        pending?.Cancel();
        pending?.Dispose();
        if (periodId is { } id) _ = CancelRemoteAsync(id);
        Refresh();
    }
}

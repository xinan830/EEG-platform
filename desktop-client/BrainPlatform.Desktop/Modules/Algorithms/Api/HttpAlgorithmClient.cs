using System.Net.Http;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Shared.Waveform;

namespace BrainPlatform.Desktop.Modules.Algorithms.Api;

public sealed partial class HttpAlgorithmClient : IAlgorithmClient, IRecordingRegistrationClient
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient httpClient;

    public Task<SignalPreviewResponse> GetSignalPreviewAsync(string recordingId, SignalPreviewRequest request, CancellationToken cancellationToken) =>
        SendAsync<SignalPreviewResponse>(HttpMethod.Post,
            $"api/recordings/{Uri.EscapeDataString(RequireId(recordingId))}/signal-preview", request, cancellationToken);

    public HttpAlgorithmClient(HttpClient httpClient)
    {
        this.httpClient = httpClient ?? throw new ArgumentNullException(nameof(httpClient));
    }

    public async Task<IReadOnlyList<AlgorithmCatalogItem>> ListAlgorithmsAsync(CancellationToken cancellationToken)
    {
        var response = await SendAsync<AlgorithmCatalogResponse>(
            HttpMethod.Get, "api/algorithms", null, cancellationToken);
        return response.Algorithms;
    }

    public Task<AnalysisRunResponse> CreateRunAsync(
        AnalysisRunRequest request,
        CancellationToken cancellationToken) =>
        SendAsync<AnalysisRunResponse>(HttpMethod.Post, "api/runs", request, cancellationToken);

    public Task<AnalysisRunResponse> EnsureRunAsync(
        AnalysisRunRequest request,
        CancellationToken cancellationToken) =>
        SendAsync<AnalysisRunResponse>(HttpMethod.Post, "api/runs/ensure", request, cancellationToken);

    public Task<RegisteredRecording> RegisterWpfRecordingAsync(
        string sourceDirectory,
        CancellationToken cancellationToken,
        IReadOnlyList<MontageProfile>? analysisMontageProfiles = null)
    {
        if (string.IsNullOrWhiteSpace(sourceDirectory))
        {
            throw new ArgumentException("记录目录不能为空。", nameof(sourceDirectory));
        }

        return SendAsync<RegisteredRecording>(
            HttpMethod.Post,
            "api/recordings/register-wpf",
            new WpfRecordingRegistrationRequest(sourceDirectory, AnalysisMontageProfiles: analysisMontageProfiles ?? []),
            cancellationToken);
    }

    public Task<AnalysisRunResponse> GetRunAsync(string runId, CancellationToken cancellationToken) =>
        SendAsync<AnalysisRunResponse>(
            HttpMethod.Get, $"api/runs/{Uri.EscapeDataString(RequireId(runId))}", null, cancellationToken);

    public Task<AnalysisRunResponse> CancelRunAsync(string runId, CancellationToken cancellationToken) =>
        SendAsync<AnalysisRunResponse>(HttpMethod.Post,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/cancel", null, cancellationToken);

    public async Task<IReadOnlyList<RunArtifact>> ListArtifactsAsync(
        string runId,
        CancellationToken cancellationToken)
    {
        return await SendAsync<List<RunArtifact>>(
            HttpMethod.Get, $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/artifacts", null, cancellationToken);
    }

    public Task<StructuredPreviewResponse> GetStructuredPreviewAsync(
        string runId,
        int maxCells,
        CancellationToken cancellationToken)
    {
        if (maxCells is < 1 or > 1_000_000)
        {
            throw new ArgumentOutOfRangeException(nameof(maxCells));
        }

        return SendAsync<StructuredPreviewResponse>(
            HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/structured-preview?max_cells={maxCells}",
            null,
            cancellationToken);
    }

    public Task<WindowPreviewResponse> GetWindowPreviewAsync(
        string runId,
        long? cursorSample,
        double? cursorSeconds,
        CancellationToken cancellationToken)
    {
        if ((cursorSample is null) == (cursorSeconds is null))
            throw new ArgumentException("结果窗口读取必须且只能提供一种游标坐标。");
        var query = cursorSample is long sample
            ? $"cursor_sample={sample}"
            : $"cursor_s={Uri.EscapeDataString(cursorSeconds!.Value.ToString("R", System.Globalization.CultureInfo.InvariantCulture))}";
        return SendAsync<WindowPreviewResponse>(
            HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/window-preview?{query}",
            null,
            cancellationToken);
    }

    public Task<PsdRunSummaryResponse> GetPsdSummaryAsync(
        string runId,
        CancellationToken cancellationToken) =>
        SendAsync<PsdRunSummaryResponse>(
            HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/psd-summary",
            null,
            cancellationToken);

    public Task<TopomapResponse> GetRunTopomapAsync(string runId, long cursorSample,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
    {
        var query = $"cursor_sample={cursorSample}" + FieldQuery(fieldIds);
        return SendAsync<TopomapResponse>(HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/topomap?{query}",
            null, cancellationToken);
    }

    public Task<TopomapResponse> GetRunSummaryTopomapAsync(string runId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
    {
        var query = "scope=summary" + FieldQuery(fieldIds);
        return SendAsync<TopomapResponse>(HttpMethod.Get,
            $"api/runs/{Uri.EscapeDataString(RequireId(runId))}/topomap?{query}",
            null, cancellationToken);
    }

    public Task<TopomapResponse> GetDynamicTopomapAsync(string windowId, string? projectId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
    {
        var query = FieldQuery(fieldIds);
        if (!string.IsNullOrWhiteSpace(projectId)) query += $"&project_id={Uri.EscapeDataString(projectId)}";
        return SendAsync<TopomapResponse>(HttpMethod.Get,
            $"api/analysis-windows/{Uri.EscapeDataString(RequireId(windowId))}/topomap?{query}",
            null, cancellationToken);
    }

    public Task<ResultScalarsResponse> GetDynamicScalarValuesAsync(string windowId, string? projectId,
        CancellationToken cancellationToken, IReadOnlyList<string> fieldIds)
    {
        var query = FieldQuery(fieldIds).TrimStart('&');
        if (!string.IsNullOrWhiteSpace(projectId)) query += $"&project_id={Uri.EscapeDataString(projectId)}";
        return SendAsync<ResultScalarsResponse>(HttpMethod.Get,
            $"api/analysis-windows/{Uri.EscapeDataString(RequireId(windowId))}/scalar-values?{query}",
            null, cancellationToken);
    }

    public Task<DynamicWindowResponse> EnsureDynamicWindowAsync(
        DynamicWindowRequest request,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(request);
        if (request.CursorSample < 0) throw new ArgumentOutOfRangeException(nameof(request));
        return SendAsync<DynamicWindowResponse>(
            HttpMethod.Post, "api/analysis-windows/ensure", request, cancellationToken);
    }

    public Task<DynamicWindowResponse> GetDynamicWindowAsync(
        string windowId,
        string? projectId,
        CancellationToken cancellationToken)
    {
        var query = string.IsNullOrWhiteSpace(projectId)
            ? string.Empty
            : $"?project_id={Uri.EscapeDataString(projectId)}";
        return SendAsync<DynamicWindowResponse>(
            HttpMethod.Get,
            $"api/analysis-windows/{Uri.EscapeDataString(RequireId(windowId))}{query}",
            null,
            cancellationToken);
    }

    public Task<TnkPlaybackEventBatchResponse> GetTnkPlaybackEventsAsync(
        string deliveryId, long afterSequence, string? projectId, CancellationToken cancellationToken)
    {
        if (afterSequence < 0) throw new ArgumentOutOfRangeException(nameof(afterSequence));
        var query = $"after_sequence={afterSequence}&limit=256" +
            (string.IsNullOrWhiteSpace(projectId) ? "" : $"&project_id={Uri.EscapeDataString(projectId)}");
        return SendAsync<TnkPlaybackEventBatchResponse>(
            HttpMethod.Get,
            $"api/analysis-windows/playback/{Uri.EscapeDataString(RequireId(deliveryId))}/events?{query}",
            null,
            cancellationToken);
    }

    public async Task CloseTnkPlaybackEventsAsync(string deliveryId, string? projectId,
        CancellationToken cancellationToken)
    {
        var query = string.IsNullOrWhiteSpace(projectId)
            ? ""
            : $"?project_id={Uri.EscapeDataString(projectId)}";
        await SendAsync<JsonElement>(
            HttpMethod.Delete,
            $"api/analysis-windows/playback/{Uri.EscapeDataString(RequireId(deliveryId))}/events{query}",
            null,
            cancellationToken).ConfigureAwait(false);
    }

    public Task<DynamicSubscriptionResponse> SubscribeDynamicWindowAsync(
        string windowId,
        string requestId,
        string? projectId,
        CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(requestId)) throw new ArgumentException("请求 ID 不能为空。", nameof(requestId));
        return SendAsync<DynamicSubscriptionResponse>(
            HttpMethod.Post,
            $"api/analysis-windows/{Uri.EscapeDataString(RequireId(windowId))}/subscriptions",
            new { request_id = requestId, project_id = projectId },
            cancellationToken);
    }

    public Task<DynamicSubscriptionResponse> CancelDynamicSubscriptionAsync(
        string subscriptionId,
        string? projectId,
        CancellationToken cancellationToken)
    {
        var query = string.IsNullOrWhiteSpace(projectId)
            ? string.Empty
            : $"?project_id={Uri.EscapeDataString(projectId)}";
        return SendAsync<DynamicSubscriptionResponse>(
            HttpMethod.Delete,
            $"api/analysis-windows/subscriptions/{Uri.EscapeDataString(RequireId(subscriptionId))}{query}",
            null,
            cancellationToken);
    }

    private async Task<T> SendAsync<T>(
        HttpMethod method,
        string relativePath,
        object? payload,
        CancellationToken cancellationToken)
    {
        using var request = new HttpRequestMessage(method, relativePath);
        var requestId = Guid.NewGuid().ToString("N");
        request.Headers.TryAddWithoutValidation("X-Request-ID", requestId);
        if (payload is not null)
        {
            request.Content = JsonContent.Create(payload, options: JsonOptions);
        }

        var started = System.Diagnostics.Stopwatch.StartNew();
        HttpResponseMessage response;
        try
        {
            response = await httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken)
                .ConfigureAwait(false);
        }
        catch (Exception exception) when (exception is not OperationCanceledException || !cancellationToken.IsCancellationRequested)
        {
            DesktopLog.Error($"http_failed request_id={requestId} method={method.Method} path={relativePath} elapsed_ms={started.Elapsed.TotalMilliseconds:0.0}", exception);
            throw;
        }
        using (response)
        {
            var identity = DiagnosticIdentity(payload);
            DesktopLog.Info($"http_completed request_id={requestId} method={method.Method} path={relativePath} status={(int)response.StatusCode} elapsed_ms={started.Elapsed.TotalMilliseconds:0.0} stage=response_headers{identity}");
            if (!response.IsSuccessStatusCode)
            {
                throw await CreateExceptionAsync(response, cancellationToken).ConfigureAwait(false);
            }

            var result = DesktopLog.PerformanceDiagnosticsEnabled && relativePath.StartsWith("api/analysis-windows/", StringComparison.Ordinal)
                ? await ReadMeasuredResponseAsync<T>(response, requestId, relativePath, identity, cancellationToken).ConfigureAwait(false)
                : await response.Content.ReadFromJsonAsync<T>(JsonOptions, cancellationToken).ConfigureAwait(false);
            if (result is AnalysisRunResponse run) CurrentAlgorithmResult.Require(run);
            return result ?? throw new AlgorithmApiException(
                response.StatusCode, "EMPTY_RESPONSE", "算法服务返回了空响应。");
        }
    }

    private static async Task<AlgorithmApiException> CreateExceptionAsync(
        HttpResponseMessage response,
        CancellationToken cancellationToken)
    {
        var code = response.StatusCode switch
        {
            HttpStatusCode.NotFound => "RESOURCE_NOT_FOUND",
            HttpStatusCode.UnprocessableEntity => "REQUEST_INVALID",
            HttpStatusCode.Conflict => "REQUEST_CONFLICT",
            _ => "ALGORITHM_API_ERROR",
        };
        var message = $"算法服务请求失败（HTTP {(int)response.StatusCode}）。";
        try
        {
            using var document = JsonDocument.Parse(
                await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false));
            if (document.RootElement.ValueKind != JsonValueKind.Object)
                return new AlgorithmApiException(response.StatusCode, code, message);
            if (document.RootElement.TryGetProperty("code", out var errorCode) && errorCode.ValueKind == JsonValueKind.String)
            {
                code = errorCode.GetString() ?? code;
            }
            if (document.RootElement.TryGetProperty("message", out var errorMessage) && errorMessage.ValueKind == JsonValueKind.String)
            {
                message = errorMessage.GetString() ?? message;
            }
            else if (document.RootElement.TryGetProperty("detail", out var detail))
            {
                message = detail.ValueKind switch
                {
                    JsonValueKind.String => detail.GetString() ?? message,
                    JsonValueKind.Object or JsonValueKind.Array => $"请求校验失败：{detail.GetRawText()}",
                    _ => message,
                };
            }
        }
        catch (JsonException)
        {
            // Preserve the stable HTTP-derived error when a proxy returns non-JSON.
        }

        return new AlgorithmApiException(response.StatusCode, code, message);
    }

    private static string RequireId(string value) =>
        string.IsNullOrWhiteSpace(value)
            ? throw new ArgumentException("资源 ID 不能为空。", nameof(value))
            : value;

    private static string FieldQuery(IReadOnlyList<string> fieldIds)
    {
        if (fieldIds is null || fieldIds.Count == 0 || fieldIds.Any(string.IsNullOrWhiteSpace))
            throw new ArgumentException("地形图必须提供 field_ids。", nameof(fieldIds));
        return string.Concat(fieldIds.Select(id => $"&field_ids={Uri.EscapeDataString(id)}"));
    }
}

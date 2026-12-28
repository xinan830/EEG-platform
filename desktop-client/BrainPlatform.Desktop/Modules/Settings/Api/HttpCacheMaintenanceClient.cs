using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using BrainPlatform.Desktop.Modules.Settings.Services;

namespace BrainPlatform.Desktop.Modules.Settings.Api;

public sealed class HttpCacheMaintenanceClient(HttpClient httpClient) : ICacheMaintenanceClient
{
    public Task<BackendCacheClearResult> ClearAsync(CancellationToken cancellationToken) =>
        ClearAsync(categories: null, cancellationToken);

    public async Task<BackendCacheSummary> GetSummaryAsync(CancellationToken cancellationToken)
    {
        var requestId = Guid.NewGuid().ToString("N");
        using var request = new HttpRequestMessage(HttpMethod.Get, "api/maintenance/cache/summary");
        request.Headers.Add("X-Request-ID", requestId);
        using var response = await httpClient.SendAsync(request, cancellationToken).ConfigureAwait(false);
        DesktopLog.Info($"cache_summary_http request_id={requestId} status={(int)response.StatusCode}");
        if (!response.IsSuccessStatusCode)
            throw await BuildErrorAsync(response, requestId, cancellationToken).ConfigureAwait(false);
        var summary = await response.Content.ReadFromJsonAsync<BackendCacheSummary>(cancellationToken).ConfigureAwait(false);
        if (summary is null || summary.TotalDiskBytes < 0 || summary.TotalMemoryBytes < 0 || summary.TotalFiles < 0)
            throw new InvalidOperationException("缓存服务返回了无效的缓存统计结果。");
        return summary;
    }

    public async Task<BackendCacheClearResult> ClearAsync(IReadOnlyList<string>? categories, CancellationToken cancellationToken)
    {
        var requestId = Guid.NewGuid().ToString("N");
        object payload = categories is null ? new { } : new { categories };
        using var request = new HttpRequestMessage(HttpMethod.Post, "api/maintenance/cache/clear")
        {
            Content = JsonContent.Create(payload),
        };
        request.Headers.Add("X-Request-ID", requestId);
        using var response = await httpClient.SendAsync(request, cancellationToken).ConfigureAwait(false);
        DesktopLog.Info($"cache_clear_http request_id={requestId} status={(int)response.StatusCode}");
        if (!response.IsSuccessStatusCode)
            throw await BuildErrorAsync(response, requestId, cancellationToken).ConfigureAwait(false);
        var result = await response.Content.ReadFromJsonAsync<BackendCacheClearResult>(cancellationToken).ConfigureAwait(false);
        if (result is null || result.Status != "cleared" || result.DeletedWindows < 0 ||
            result.DeletedSessions < 0 || result.DeletedAttempts < 0 || result.DeletedSubscriptions < 0 ||
            result.DeletedFiles < 0 || result.FreedBytes < 0 || result.InvalidatedRuns < 0 ||
            result.ClearedMemoryEntries < 0 || result.FreedMemoryBytes < 0 ||
            result.DeletedMriFiles < 0 || result.FreedMriBytes < 0)
            throw new InvalidOperationException("缓存服务返回了无效的清理结果。");
        return result;
    }

    private static async Task<InvalidOperationException> BuildErrorAsync(
        HttpResponseMessage response, string requestId, CancellationToken cancellationToken)
    {
        var message = $"缓存服务返回 HTTP {(int)response.StatusCode}，请稍后重试。";
        try
        {
            using var error = JsonDocument.Parse(await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false));
            if (error.RootElement.ValueKind == JsonValueKind.Object &&
                error.RootElement.TryGetProperty("message", out var detail) && detail.ValueKind == JsonValueKind.String)
                message = detail.GetString() ?? message;
        }
        catch (JsonException) { /* A non-JSON proxy error retains the HTTP diagnostic. */ }
        return new InvalidOperationException($"{message}（请求 {requestId}）");
    }
}

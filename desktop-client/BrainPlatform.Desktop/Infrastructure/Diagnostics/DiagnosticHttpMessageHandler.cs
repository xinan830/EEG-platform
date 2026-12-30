using System.Diagnostics;
using System.Net.Http;

namespace BrainPlatform.Desktop.Infrastructure.Diagnostics;

/// <summary>Flows a user-action correlation ID across related HTTP calls and retries.</summary>
public static class DiagnosticActionScope
{
    private static readonly AsyncLocal<string?> Current = new();

    public static string? CurrentActionId => Current.Value;

    internal static IDisposable BeginCommand(Delegate command)
    {
        var scope = Begin(CurrentActionId);
        DesktopLog.Info($"command action_id={CurrentActionId} name={command.Method.DeclaringType?.Name}.{command.Method.Name}");
        return scope;
    }

    public static IDisposable Begin(string? actionId = null)
    {
        var previous = Current.Value;
        Current.Value = string.IsNullOrWhiteSpace(actionId) ? Guid.NewGuid().ToString("N") : actionId;
        return new ScopeHandle(previous);
    }

    private sealed class ScopeHandle(string? previous) : IDisposable
    {
        private bool _disposed;

        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            Current.Value = previous;
        }
    }
}

/// <summary>Correlates local HTTP calls without logging their bodies.</summary>
public sealed class DiagnosticHttpMessageHandler(HttpMessageHandler innerHandler) : DelegatingHandler(innerHandler)
{
    protected override async Task<HttpResponseMessage> SendAsync(
        HttpRequestMessage request,
        CancellationToken cancellationToken)
    {
        var requestId = request.Headers.TryGetValues("X-Request-ID", out var existing)
            ? existing.SingleOrDefault() ?? Guid.NewGuid().ToString("N")
            : Guid.NewGuid().ToString("N");
        request.Headers.Remove("X-Request-ID");
        request.Headers.TryAddWithoutValidation("X-Request-ID", requestId);

        var actionId = request.Headers.TryGetValues("X-Action-Id", out var existingAction)
            ? existingAction.SingleOrDefault()
            : DiagnosticActionScope.CurrentActionId;
        if (!string.IsNullOrWhiteSpace(actionId))
        {
            request.Headers.Remove("X-Action-Id");
            request.Headers.TryAddWithoutValidation("X-Action-Id", actionId);
        }

        var actionLabel = string.IsNullOrWhiteSpace(actionId) ? "-" : actionId;
        var stopwatch = Stopwatch.StartNew();
        try
        {
            var response = await base.SendAsync(request, cancellationToken);
            DesktopLog.Info($"http_completed request_id={requestId} action_id={actionLabel} method={request.Method.Method} path={request.RequestUri?.AbsolutePath} status={(int)response.StatusCode} elapsed_ms={stopwatch.Elapsed.TotalMilliseconds:0.0}");
            return response;
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            DesktopLog.Info($"http_cancelled request_id={requestId} action_id={actionLabel} method={request.Method.Method} path={request.RequestUri?.AbsolutePath} elapsed_ms={stopwatch.Elapsed.TotalMilliseconds:0.0}");
            throw;
        }
        catch (Exception exception)
        {
            DesktopLog.Error($"http_failed request_id={requestId} action_id={actionLabel} method={request.Method.Method} path={request.RequestUri?.AbsolutePath} elapsed_ms={stopwatch.Elapsed.TotalMilliseconds:0.0}", exception);
            throw;
        }
    }
}

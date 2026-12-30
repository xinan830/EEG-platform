using System.Net;
using System.Net.Http;
using BrainPlatform.Desktop.Infrastructure.Diagnostics;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Infrastructure;

public sealed class DesktopDiagnosticsTests
{
    [Fact]
    public void Sanitize_redacts_paths_and_secrets_without_truncating_trailing_fields()
    {
        var raw = @"open failed path=C:\Users\Alice\eeg.edf server=\\host\share\rec.bdf token=secret123 status=500 elapsed_ms=12.3";
        var cleaned = DesktopLog.SanitizeForTests(raw);
        var hidden = DesktopLog.SanitizeForTests(@"path=C:\Sample Folder\private.edf Authorization: Bearer dummy_value status=400");
        Assert.DoesNotContain("private", hidden);
        Assert.DoesNotContain("dummy_value", hidden);
        Assert.Contains("status=400", hidden);

        Assert.DoesNotContain(@"C:\Users\Alice", cleaned);
        Assert.DoesNotContain(@"\\host\share", cleaned);
        Assert.DoesNotContain("secret123", cleaned);
        Assert.Contains("status=500", cleaned);
        Assert.Contains("elapsed_ms=12.3", cleaned);
        Assert.Contains("token=<redacted>", cleaned);
    }

    [Fact]
    public async Task DiagnosticHttpMessageHandler_propagates_action_and_request_ids_and_handles_cancel()
    {
        string? seenRequestId = null;
        string? seenActionId = null;
        var stub = new StubHandler(async (req, ct) =>
        {
            seenRequestId = req.Headers.GetValues("X-Request-ID").Single();
            seenActionId = req.Headers.GetValues("X-Action-Id").Single();
            if (req.RequestUri!.AbsolutePath == "/cancel")
            {
                await Task.Delay(Timeout.Infinite, ct);
            }
            return new HttpResponseMessage(HttpStatusCode.OK);
        });

        using var client = new HttpClient(new DiagnosticHttpMessageHandler(stub))
        {
            BaseAddress = new Uri("http://127.0.0.1:8000/"),
        };
        using (DiagnosticActionScope.Begin("act-test-1"))
        {
            var resp = await client.GetAsync("/ok");
            Assert.Equal(HttpStatusCode.OK, resp.StatusCode);
            Assert.False(string.IsNullOrWhiteSpace(seenRequestId));
            Assert.Equal("act-test-1", seenActionId);

            using var cts = new CancellationTokenSource();
            cts.Cancel();
            await Assert.ThrowsAnyAsync<OperationCanceledException>(() => client.GetAsync("/cancel", cts.Token));
        }

        Assert.Null(DiagnosticActionScope.CurrentActionId);
    }

    [Fact]
    public async Task Commands_group_related_requests_but_not_distinct_user_actions()
    {
        var calls = new List<(string Action, string Request)>();
        using var client = new HttpClient(new DiagnosticHttpMessageHandler(new StubHandler((request, _) =>
        {
            calls.Add((request.Headers.GetValues("X-Action-Id").Single(), request.Headers.GetValues("X-Request-ID").Single()));
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK));
        })));
        Task? pending = null;
        async Task Fetch()
        {
            await Task.Yield();
            using var first = await client.GetAsync("http://localhost/first");
            using var second = await client.GetAsync("http://localhost/second");
        }
        var command = new BrainPlatform.Desktop.Shared.Mvvm.RelayCommand(() => pending = Fetch());
        command.Execute(null);
        await pending!;
        command.Execute(null);
        await pending!;
        Assert.Null(DiagnosticActionScope.CurrentActionId);
        Assert.Equal(4, calls.Select(c => c.Request).Distinct().Count());
        Assert.Equal(calls[0].Action, calls[1].Action);
        Assert.NotEqual(calls[0].Action, calls[2].Action);
    }

    private sealed class StubHandler(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> fn)
        : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
            => fn(request, cancellationToken);
    }
}

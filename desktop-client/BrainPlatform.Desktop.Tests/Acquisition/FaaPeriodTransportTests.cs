using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Runtime;

namespace BrainPlatform.Desktop.Tests.Acquisition;

public sealed class FaaPeriodTransportTests
{
    [Fact]
    public async Task Controls_wait_for_sample_ack_and_finish_retry_keeps_original_boundary()
    {
        var session = Guid.NewGuid();
        var handler = new Handler(session);
        using var http = new HttpClient(handler) { BaseAddress = new Uri("http://localhost/") };
        await using var bridge = new HttpLiveSampleAccessBridge(http);
        var uploading = bridge.PublishAsync(Batch(session, 1000), CancellationToken.None);
        await handler.UploadStarted.Task;
        var starting = bridge.StartFaaPeriodAsync(session, "p", "睁眼", "preview", CancellationToken.None);
        Assert.False(starting.IsCompleted);
        Assert.Null(handler.StartBoundary);
        handler.ReleaseUpload.SetResult();
        await uploading;
        await starting;
        Assert.Equal(1200L, handler.StartBoundary);
        handler.HoldUpload = false;
        await bridge.PublishAsync(Batch(session, 1200), CancellationToken.None);
        await Assert.ThrowsAsync<HttpRequestException>(() => bridge.FinishFaaPeriodAsync(session, "p", CancellationToken.None));
        await bridge.PublishAsync(Batch(session, 1400), CancellationToken.None);
        var report = await bridge.FinishFaaPeriodAsync(session, "p", CancellationToken.None);
        Assert.Equal([1400L, 1400L], handler.FinishBoundaries);
        Assert.Equal(1400L, report.EndSample);
    }

    private static AcquisitionAnalysisBatch Batch(Guid session, long first) => new(session,
        new AcquisitionStreamMetadata("device", "device", 200,
            [new AcquisitionChannel(0, 0, "F3", AcquisitionChannelKind.Reference, "V"),
             new AcquisitionChannel(1, 1, "F4", AcquisitionChannelKind.Reference, "V")], 1, DateTimeOffset.UtcNow),
        new AcquisitionBatch(first, 200, 2, new double[400], DateTimeOffset.UtcNow), null, "recording");

    private sealed class Handler(Guid session) : HttpMessageHandler
    {
        internal TaskCompletionSource UploadStarted = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal TaskCompletionSource ReleaseUpload = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal long? StartBoundary;
        internal List<long> FinishBoundaries = [];
        internal bool HoldUpload = true;

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            var path = request.RequestUri!.AbsolutePath;
            if (path.EndsWith("/batches/binary"))
            {
                UploadStarted.TrySetResult();
                if (HoldUpload) await ReleaseUpload.Task.WaitAsync(cancellationToken);
                var query = request.RequestUri.Query.TrimStart('?').Split('&').Select(part => part.Split('=')).ToDictionary(part => part[0], part => part[1]);
                var end = long.Parse(query["first_sample_counter"]) + int.Parse(query["sample_count"]);
                return Ok(new { type = "live_samples_accepted", schema_version = "live-sample-ack-v2",
                    session_id = session.ToString("N"), range = new { high_watermark_sample = end - 1 }, updates = Array.Empty<object>() });
            }
            if (path.EndsWith("/faa-periods"))
            {
                var body = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
                StartBoundary = body.GetProperty("start_sample").GetInt64();
                return Ok(FaaLiveTests.Report(session, "p", "collecting") with { StartSample = StartBoundary.Value, EndSample = StartBoundary.Value, DurationS = 0, AnalyzedS = 0 }, true);
            }
            if (path.EndsWith("/finish"))
            {
                var body = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
                var end = body.GetProperty("end_sample").GetInt64();
                FinishBoundaries.Add(end);
                if (FinishBoundaries.Count == 1) throw new HttpRequestException("Lost response after server accepted finish");
                return Ok(FaaLiveTests.Report(session, "p", "running") with { StartSample = StartBoundary!.Value, EndSample = end,
                    DurationS = (end - StartBoundary.Value) / 200d, AnalyzedS = 0 }, true);
            }
            return Ok(new { });
        }

        private static HttpResponseMessage Ok(object body, bool snakeCase = false) => new(HttpStatusCode.OK)
        { Content = JsonContent.Create(body, options: snakeCase ? new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower } : null) };
    }
}

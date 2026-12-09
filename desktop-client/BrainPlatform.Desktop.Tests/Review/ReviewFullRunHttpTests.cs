using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewFullRunHttpTests
{
    [Fact]
    public async Task Paged_preview_serializes_bounds_and_reads_explicit_page_contract()
    {
        var preview = ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        using var http = new HttpClient(new Handler(request =>
        {
            Assert.Equal("/api/runs/run-stft-1/structured-preview-page", request.RequestUri!.AbsolutePath);
            Assert.Contains("start_window=128", request.RequestUri.Query);
            Assert.Contains("max_cells=100000", request.RequestUri.Query);
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new StructuredPreviewPage(preview, 128, 131, null)),
            };
        })) { BaseAddress = new Uri("http://localhost/") };
        var result = await new HttpAlgorithmClient(http).GetStructuredPreviewPageAsync(
            preview.RunId, 128, 100_000, CancellationToken.None);
        Assert.Equal(128, result.StartWindow);
        Assert.Equal(131, result.TotalWindows);
        Assert.Null(result.NextWindow);
        Assert.Equal(preview.RunId, result.Preview.RunId);
        Assert.Equal(preview.Arrays["power_db"].ToString(), result.Preview.Arrays["power_db"].ToString());
    }

    [Fact]
    public async Task Paged_preview_preserves_backend_integrity_error_code()
    {
        using var http = new HttpClient(new Handler(_ => new HttpResponseMessage(HttpStatusCode.Conflict)
        {
            Content = JsonContent.Create(new { code = "ARTIFACT_INTEGRITY_FAILED", message = "结果校验失败" }),
        })) { BaseAddress = new Uri("http://localhost/") };
        var error = await Assert.ThrowsAsync<AlgorithmApiException>(() =>
            new HttpAlgorithmClient(http).GetStructuredPreviewPageAsync("run", 0, 100_000, CancellationToken.None));
        Assert.Equal("ARTIFACT_INTEGRITY_FAILED", error.Code);
    }

    [Fact]
    public async Task Paged_preview_with_compact_and_array_filter_appends_expected_query_params()
    {
        var preview = ReviewFullRunAnalysisTests.BuildStftStructuredPreview();
        using var http = new HttpClient(new Handler(request =>
        {
            Assert.Contains("evidence_mode=none", request.RequestUri!.Query);
            Assert.Contains("array_keys=power_db", request.RequestUri.Query);
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new StructuredPreviewPage(preview, 0, 4, null)),
            };
        })) { BaseAddress = new Uri("http://localhost/") };
        var result = await new HttpAlgorithmClient(http).GetStructuredPreviewPageAsync(
            preview.RunId, 0, 500_000, "none", "power_db", CancellationToken.None);
        Assert.Equal(preview.RunId, result.Preview.RunId);
    }

    private sealed class Handler(Func<HttpRequestMessage, HttpResponseMessage> responder) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token) =>
            Task.FromResult(responder(request));
    }
}

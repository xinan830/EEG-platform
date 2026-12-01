using System.Globalization;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Api;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Iapf;

namespace BrainPlatform.Desktop.Tests.Algorithms;

public sealed class IapfFitTests
{
    [Fact]
    public async Task HttpClientUsesInvariantAbsoluteCursorAndParsesSnakeCaseFields()
    {
        var previous = CultureInfo.CurrentCulture;
        string? uri = null;
        using var http = Http((request, _) =>
        {
            uri = request.RequestUri!.PathAndQuery;
            return Task.FromResult(Reply(Fit()));
        });
        try
        {
            CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo("fr-FR");
            var fit = await new HttpAlgorithmClient(http).GetIapfFitAsync("run", 20.25, default);
            Assert.Equal("/api/runs/run/iapf-fit?cursor_s=20.25", uri);
            Assert.Equal("O1", fit.Metadata?.Channel);
            Assert.Equal("rejected", fit.Metadata?.FitStatus);
            Assert.Null(fit.Metadata?.AdoptedValueHz);
            Assert.Equal("log10(V^2/Hz)", fit.ArrayUnits["model_fit_log10"]);
            await Assert.ThrowsAsync<ArgumentOutOfRangeException>(() =>
                new HttpAlgorithmClient(http).GetIapfFitAsync("run", double.NaN, default));
        }
        finally { CultureInfo.CurrentCulture = previous; }
    }

    [Fact]
    public async Task NullDiagnosticFormattingAndBoundaryToleranceWork()
    {
        using var http = Http((_, _) => Task.FromResult(Reply(Fit(end: 20.000001) with
        {
            Metadata = Fit(end: 20.000001).Metadata! with { RoiLabel = "Pz-REF + 虚拟Oz((O1-REF+O2-REF)/2)", PeakHz = null, CogHz = null }
        })));
        using var model = new IapfFitViewModel();
        Assert.Equal("后枕 ROI（Pz + Oz / 虚拟Oz）", model.RoiBadgeText);
        await model.LoadAsync(new HttpAlgorithmClient(http), Run(), 20, "O1", 20);
        Assert.NotNull(model.Result);
        Assert.Equal("后枕 ROI：Pz-REF + 虚拟Oz((O1-REF+O2-REF)/2)", model.RoiBadgeText);
        Assert.Contains("Pz-REF + 虚拟Oz((O1-REF+O2-REF)/2)", model.DiagnosticText);
        Assert.DoesNotContain("不可用  Hz", model.DiagnosticText);
        Assert.DoesNotContain("Peak= Hz", model.DiagnosticText);
        Assert.Contains("Peak=--", model.DiagnosticText);
    }

    [Fact]
    public async Task LateResponseCannotReplaceNewWindowAndRepeatedSelectionDoesNotReload()
    {
        var pending = new TaskCompletionSource<HttpResponseMessage>(TaskCreationOptions.RunContinuationsAsynchronously);
        var calls = 0;
        CancellationToken firstToken = default;
        using var http = Http((_, token) =>
        {
            calls++;
            if (calls == 1) { firstToken = token; return pending.Task; }
            return Task.FromResult(Reply(Fit(end: 22)));
        });
        using var model = new IapfFitViewModel();
        var client = new HttpAlgorithmClient(http);
        var old = model.LoadAsync(client, Run(), 20, "O1", 20);
        await model.LoadAsync(client, Run(), 22, "O1", 22);
        Assert.True(firstToken.IsCancellationRequested);
        pending.SetResult(Reply(Fit()));
        await old;
        Assert.Equal(22, model.Result?.Metadata?.ActualRange?.EndSeconds);
        await model.LoadAsync(client, Run(), 22.5, "O1", 22);
        Assert.Equal(2, calls);
        Assert.Contains("拟合未采用", model.StatusText);
    }

    [Theory]
    [InlineData("channel")]
    [InlineData("window")]
    [InlineData("run")]
    [InlineData("recording")]
    [InlineData("version")]
    [InlineData("implementation")]
    [InlineData("unit")]
    [InlineData("axis")]
    [InlineData("shape")]
    [InlineData("nonfinite")]
    public async Task InvalidDiagnosticClearsPreviousCurves(string mismatch)
    {
        var fit = Fit();
        fit = mismatch switch
        {
            "channel" => fit with { Metadata = fit.Metadata! with { Channel = "O2" } },
            "window" => fit with { Metadata = fit.Metadata! with { ActualRange = new(2, 22) } },
            "run" => fit with { RunId = "other" },
            "recording" => fit with { RecordingId = "other" },
            "version" => fit with { ScientificVersion = "old" },
            "implementation" => fit with { ImplementationIdentity = "old" },
            "unit" => fit with { ArrayUnits = new Dictionary<string, string> { ["model_fit_log10"] = "dB" } },
            "axis" => fit with { Axes = new Dictionary<string, double[]> { ["fit_frequency_hz"] = [4, 3] } },
            "shape" => fit with { Arrays = new Dictionary<string, double[]> { ["model_fit_log10"] = [-10] } },
            _ => fit with { Arrays = new Dictionary<string, double[]> { ["model_fit_log10"] = [double.NaN, -10] } },
        };
        var calls = 0;
        using var http = Http((_, _) => Task.FromResult(Reply(++calls == 1 ? Fit() : fit)));
        using var model = new IapfFitViewModel();
        var client = new HttpAlgorithmClient(http);
        await model.LoadAsync(client, Run(), 20, "O1", 20);
        Assert.NotNull(model.Result);
        model.Clear();
        await model.LoadAsync(client, Run(), 20, "O1", 20);
        Assert.Null(model.Result);
        Assert.Contains("不可用", model.StatusText);
    }

    [Fact]
    public async Task SeparatePanelsAndDisposeKeepIndependentState()
    {
        var pending = new TaskCompletionSource<HttpResponseMessage>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var http = Http((_, _) => pending.Task);
        using var first = new IapfFitViewModel();
        using var second = new IapfFitViewModel();
        var client = new HttpAlgorithmClient(http);
        var loading = first.LoadAsync(client, Run(), 20, "O1", 20);
        Assert.Equal("尚无拟合诊断。", second.StatusText);
        first.Dispose();
        pending.SetResult(Reply(Fit()));
        await loading;
        Assert.Null(first.Result);
        await first.LoadAsync(client, Run(), 20, "O1", 20);
        Assert.Null(first.Result);
    }

    [Fact]
    public async Task BeforeFirstWindowRemainsEmpty()
    {
        using var http = Http((_, _) => Task.FromResult(Reply(Fit() with
        { Status = "not_reached", Metadata = null, Axes = new Dictionary<string, double[]>(),
          AxisUnits = new Dictionary<string, string>(), Arrays = new Dictionary<string, double[]>(),
          ArrayUnits = new Dictionary<string, string>() })));
        using var model = new IapfFitViewModel();
        await model.LoadAsync(new HttpAlgorithmClient(http), Run(), 19, "O1", null);
        Assert.Empty(model.Result!.Arrays);
        Assert.Contains("首个完整窗口", model.StatusText);
    }

    internal static IapfFitResponse Fit(double end = 20) => new("iapf-fit-v1", "run", "recording",
        "official-iapf-v7-specparam", "iapf-runtime-v12-specparam-posterior-roi", "available", 0,
        new("O1", new(end - 20, end), "rejected", "model_r2_below_threshold", "specparam-2.0.0rc7",
            "2.0.0rc7", .79, .1, -10, 1.5, null, null, 7.5, .3, .7, 8, .8, "good", []),
        new Dictionary<string, double[]> { ["fit_frequency_hz"] = [3, 4] },
        new Dictionary<string, string> { ["fit_frequency_hz"] = "Hz" },
        new Dictionary<string, double[]> { ["model_fit_log10"] = [-10, -11],
            ["aperiodic_fit_log10"] = [-10.5, -11.5], ["flattened_log10_psd"] = [.5, .5] },
        new Dictionary<string, string> { ["model_fit_log10"] = "log10(V^2/Hz)",
            ["aperiodic_fit_log10"] = "log10(V^2/Hz)", ["flattened_log10_psd"] = "log10(P/background)" }, null);

    private static AnalysisRunResponse Run() => new("run", "recording", "official_algorithm", "completed",
        "official-iapf-v7-specparam", new(0, 30), new(0, 30), JsonSerializer.SerializeToElement(new
        { implementation_identity = "iapf-runtime-v12-specparam-posterior-roi" }), null, null, default, default);

    private static HttpResponseMessage Reply(IapfFitResponse fit) => new(HttpStatusCode.OK)
        { Content = JsonContent.Create(fit) };
    private static HttpClient Http(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> send) =>
        new(new Handler(send)) { BaseAddress = new("http://localhost/") };
    private sealed class Handler(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> send) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token) => send(request, token);
    }
}

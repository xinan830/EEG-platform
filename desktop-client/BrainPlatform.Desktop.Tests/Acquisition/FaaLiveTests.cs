using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Acquisition.ViewModels;

namespace BrainPlatform.Desktop.Tests.Acquisition;

public sealed class FaaLiveTests
{
    [Fact]
    public void Rolling_projection_preserves_value_and_inserts_unavailable_gap()
    {
        var update = Update();
        var model = new LiveScalarAnalysisViewModel("faa", "dimensionless");
        model.Begin(0);
        model.Apply(LiveFaaResult.Read(update));
        Assert.Equal(1.386, Assert.Single(model.Points).Value);
        Assert.Equal("F3-REF / F4-REF", model.RoiBadgeText);
        Assert.Contains("丢弃 0 s", model.DetailText);
        model.Apply(LiveFaaResult.Read(update with { State = "unavailable", Payload = default,
            EndSeconds = 21, StartSeconds = 1, Message = "采样缺口" }));
        Assert.Null(model.Points.Last().Value);
        Assert.Equal("--", model.LatestValueText);
    }

    [Theory]
    [InlineData("generation", 2)]
    [InlineData("montage_revision", 2)]
    [InlineData("end_sample", 4001)]
    [InlineData("end_s", 21)]
    public void Rolling_projection_rejects_stale_sample_and_montage_identity(string field, int number)
    {
        var update = Update();
        var payload = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(update.Payload)!;
        payload[field] = JsonSerializer.SerializeToElement(number);
        Assert.Throws<InvalidOperationException>(() => LiveFaaResult.Read(update with { Payload = JsonSerializer.SerializeToElement(payload) }));
    }

    [Fact]
    public void Period_contract_rejects_missing_powers_wrong_session_and_invalid_ready_quality()
    {
        var session = Guid.NewGuid();
        var report = Report(session, "p", "ready");
        report.Validate(session, "p", 0);
        Assert.Throws<InvalidOperationException>(() => report.Validate(Guid.NewGuid(), "p", 0));
        Assert.Throws<InvalidOperationException>(() => (report with { LeftAlphaUv2 = null }).Validate(session, "p", 0));
        Assert.Throws<InvalidOperationException>(() => (report with { CleanEpochs = 9 }).Validate(session, "p", 0));
        Assert.Throws<InvalidOperationException>(() => (report with { Value = double.NaN }).Validate(session, "p", 0));
    }

    [Fact]
    public async Task Period_controls_publish_backend_report_separately_and_release_remote_owner()
    {
        var client = new PeriodClient();
        using var model = new FaaPeriodViewModel(client, client.Session) { Label = "冥想", Scope = "recording" };
        await model.StartAsync();
        Assert.False(model.CanStart);
        Assert.True(model.CanFinish);
        Assert.Equal(("冥想", "recording"), (client.Label, client.Scope));
        await model.FinishAsync();
        Assert.True(model.CanStart);
        Assert.False(model.CanFinish);
        Assert.Contains("10/10", model.ReportText);
        Assert.Contains("1.386", model.ReportText);
        model.Dispose();
        Assert.True(client.Cancelled);
    }

    [Fact]
    public async Task Closing_during_start_fences_late_response_and_releases_server_buffer()
    {
        var client = new PeriodClient { DelayedStart = new(TaskCreationOptions.RunContinuationsAsynchronously) };
        var model = new FaaPeriodViewModel(client, client.Session);
        var start = model.StartAsync();
        model.Dispose();
        client.DelayedStart.SetResult(Report(client.Session, client.Id!, "collecting"));
        await start;
        Assert.Equal("尚无时段报告", model.ReportText);
        Assert.False(model.CanStart);
        Assert.True(client.Cancelled);
    }

    private static LiveAnalysisUpdate Update()
    {
        var session = Guid.NewGuid();
        var payload = JsonSerializer.SerializeToElement(new
        {
            type = "live_faa_result", schema_version = "live-faa-result-v1", algorithm_id = "faa",
            scientific_identity = "official-faa-v3", implementation_identity = "faa-live-window-v1-shared-roles",
            generation = 1, acquisition_session_id = session.ToString("N"), montage_revision = 0, state = "ready",
            channels = new[] { "F3-REF", "F4-REF" }, start_sample = 0, end_sample = 4000,
            start_s = 0, end_s = 20, time_s = 20, value = 1.386, unit = "dimensionless", quality = "clean",
            evidence = new { }, provenance = new { },
        });
        return new(session, "faa", 1, "ready", 200, payload, 0, 20, "official-faa-v3",
            StartSample: 0, EndSample: 4000, MontageRevision: 0, Generation: 1);
    }

    internal static FaaPeriodResult Report(Guid session, string id, string state) => new()
    {
        Generation = 1, SchemaVersion = "faa-period-result-v1", AcquisitionSessionId = session.ToString("N"), PeriodId = id,
        Label = "冥想", State = state, ScientificIdentity = "official-faa-v3", ImplementationIdentity = "faa-period-v1-shared-roles",
        SourceScope = "recording", MontageRevision = 0, StartSample = 200, EndSample = state == "collecting" ? 200 : 4800,
        SamplingRateHz = 200, DiscardS = 12, Channels = ["F3", "F4"], Unit = "dimensionless",
        Value = state == "ready" ? 1.386 : null, CleanEpochs = state == "ready" ? 10 : 0,
        TotalEpochs = state == "ready" ? 10 : 0, LeftAlphaUv2 = state == "ready" ? 72 : null,
        RightAlphaUv2 = state == "ready" ? 288 : null,
        CleanRatio = state == "ready" ? 1 : 0, DurationS = state == "collecting" ? 0 : 23,
        AnalyzedS = state == "collecting" ? 0 : 11,
        Provenance = JsonSerializer.SerializeToElement(new { }),
    };

    private sealed class PeriodClient : IFaaPeriodClient
    {
        internal Guid Session { get; } = Guid.NewGuid();
        internal string? Id, Label, Scope;
        internal bool Cancelled;
        internal TaskCompletionSource<FaaPeriodResult>? DelayedStart;
        public Task<FaaPeriodResult> StartFaaPeriodAsync(Guid session, string id, string label, string scope, CancellationToken token)
        {
            (Id, Label, Scope) = (id, label, scope);
            return DelayedStart?.Task ?? Task.FromResult(Report(session, id, "collecting"));
        }
        public Task<FaaPeriodResult> FinishFaaPeriodAsync(Guid session, string id, CancellationToken token) => Task.FromResult(Report(session, id, "ready"));
        public Task<FaaPeriodResult> GetFaaPeriodAsync(Guid session, string id, CancellationToken token) => Task.FromResult(Report(session, id, "ready"));
        public Task CancelFaaPeriodAsync(Guid session, string id, CancellationToken token) { Cancelled = true; return Task.CompletedTask; }
    }
}

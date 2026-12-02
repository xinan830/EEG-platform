using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Acquisition.ViewModels;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Tests.Algorithms;

public sealed class CorticalHaiTests
{
    [Fact]
    public void Missing_roles_refresh_as_unavailable_and_build_rejects_until_valid_sources_return()
    {
        var parameters = new ReviewCorticalHaiParameters();
        var recording = new RegisteredRecording("recording", "fixture", ".wpf", "now", 500, 60, ["F3", "F4"], "hash");
        parameters.RefreshInputOptions(recording, null);
        Assert.Throws<InvalidOperationException>(() => parameters.BuildConfig(60, 500, null));
        parameters.RefreshInputOptions(recording with { Channels = ["Fz", "Pz", "Oz"] }, null);
        Assert.Equal(3, parameters.BuildConfig(60, 500, null).GetProperty("channels").GetArrayLength());
        var individualized = new ReviewIndividualizedParameters("fatigue_index");
        individualized.RefreshInputOptions(recording, null);
        Assert.Throws<InvalidOperationException>(() => individualized.BuildConfig(60, 500, null));
    }

    [Fact]
    public void Projection_preserves_null_units_roles_and_virtual_source_badge()
    {
        var point = CorticalHaiProjection.Read(Values(), 0, 30, "partial", ["Fz-REF", "Pz-REF", "O1-REF", "O2-REF"]);
        Assert.Null(point.Exponents[0]);
        Assert.Equal(2d, point.Hai[1]);
        Assert.Contains("虚拟 Oz = (O1-REF + O2-REF) / 2", point.RoiText);
        var model = new CorticalHaiPresentation();
        model.Apply(point);
        Assert.Equal("不可用", model.Diagnostics[0].Exponent);
        Assert.Equal("2", model.Diagnostics[1].Hai);
        Assert.Equal("75%", model.Diagnostics[1].CleanRatio);
        var malformed = Values();
        malformed["hai"] = JsonSerializer.SerializeToElement(new[] { 1d, 2d });
        Assert.Throws<InvalidOperationException>(() => CorticalHaiProjection.Read(malformed, 0, 30, "partial", []));
    }

    [Fact]
    public void Full_result_cursor_release_and_reset_never_publish_future_values()
    {
        var model = new CorticalHaiPresentation();
        model.LoadFull(Full(), 29);
        Assert.Empty(model.Points);
        model.SetCursor(30);
        Assert.Single(model.Points);
        model.SetCursor(35);
        Assert.Equal(2, model.Points.Count);
        Assert.Equal(2, model.ChartPoints.Count);
        Assert.Equal(35d, model.CursorSeconds);
        model.ToggleSeriesCommand.Execute("Fz");
        Assert.DoesNotContain("Fz", model.VisibleSeries);
        Assert.False(model.SeriesToggles.First(t => t.Key == "Fz").IsVisible);
        model.ToggleSeriesCommand.Execute("Fz");
        Assert.Contains("Fz", model.VisibleSeries);
        model.SetCursor(30);
        Assert.Single(model.Points);
        Assert.Equal(2, model.ChartPoints.Count);
        Assert.Equal(30d, model.CursorSeconds);
        model.Clear();
        Assert.False(model.IsFullRun);
        Assert.Empty(model.Points);
    }

    [Fact]
    public void Sources_and_review_config_keep_explicit_order_and_never_substitute_missing_electrodes()
    {
        string[] names = ["O2-REF", "Pz-REF", "unused", "Fz-REF", "O1-REF"];
        Assert.Equal(["Fz-REF", "Pz-REF", "O1-REF", "O2-REF"], CorticalHaiSources.Select(names));
        Assert.Equal(["Fz-REF", "Pz-REF", "Oz-REF"], CorticalHaiSources.Select(names.Append("Oz-REF")));
        Assert.Throws<InvalidOperationException>(() => CorticalHaiSources.Select(["Fz", "Pz", "O1"]));
        var parameters = new ReviewCorticalHaiParameters();
        parameters.RefreshInputOptions(new RegisteredRecording("r", "file", ".edf", "now", 250, 60, names, "sha"), null);
        var config = parameters.BuildConfig(60, 250, null);
        Assert.Equal(30, config.GetProperty("dynamic_window_s").GetDouble());
        Assert.Equal(5, config.GetProperty("refresh_step_s").GetDouble());
        Assert.Equal("Fz-REF", config.GetProperty("channel").GetString());
        Assert.Equal(4, config.GetProperty("channels").GetArrayLength());
    }

    [Theory]
    [InlineData("session")]
    [InlineData("generation")]
    [InlineData("montage")]
    [InlineData("identity")]
    [InlineData("time")]
    [InlineData("unit")]
    [InlineData("shape")]
    public void Live_contract_rejects_stale_or_invalid_results(string mutation)
    {
        var update = LiveUpdate();
        var payload = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(update.Payload)!;
        switch (mutation)
        {
            case "session": payload["acquisition_session_id"] = JsonSerializer.SerializeToElement(Guid.NewGuid().ToString("N")); break;
            case "generation": payload["generation"] = JsonSerializer.SerializeToElement(8); break;
            case "montage": payload["montage_revision"] = JsonSerializer.SerializeToElement(8); break;
            case "identity": payload["implementation_identity"] = JsonSerializer.SerializeToElement("old"); break;
            case "time": payload["time_s"] = JsonSerializer.SerializeToElement(31); break;
            case "unit": payload["units"] = JsonSerializer.SerializeToElement(new { hai = "ratio" }); break;
            case "shape": payload["values"] = JsonSerializer.SerializeToElement(new { hai = new[] { 1d } }); break;
        }
        Assert.Throws<InvalidOperationException>(() => LiveCorticalHaiResult.Read(update with { Payload = JsonSerializer.SerializeToElement(payload) }));
    }

    [Fact]
    public void Live_projector_breaks_unavailable_and_overloaded_windows_then_clears_on_restart()
    {
        var backend = new Backend();
        using var workspace = new LiveAnalysisWorkspaceViewModel(backend, System.Windows.Threading.Dispatcher.CurrentDispatcher, _ => { });
        var model = new CorticalHaiPresentation();
        var card = new LiveAnalysisCardViewModel(workspace, "cortical_hai", "皮质与快慢波", "1/f · HAI",
            LiveAnalysisPanelKind.CorticalHai, [], null, null, windowSeconds: 30, corticalHaiAnalysis: model);
        var update = LiveUpdate();
        LiveAnalysisCardProjector.Apply(card, update);
        Assert.Single(model.Points);
        Assert.Null(model.Points[0].Exponents[0]);
        LiveAnalysisCardProjector.Apply(card, update with { State = "unavailable", Payload = default, StartSeconds = 5, EndSeconds = 35 });
        Assert.All(model.Points[^1].Hai, Assert.Null);
        LiveAnalysisCardProjector.Apply(card, update with { State = "overloaded", StartSeconds = 10, EndSeconds = 40 });
        Assert.Equal(3, model.Points.Count);
        Assert.All(model.Points[^1].Exponents, Assert.Null);
        LiveAnalysisCardProjector.Apply(card, update with { State = "warming_up", Payload = default });
        Assert.Empty(model.Points);
    }

    private static Dictionary<string, JsonElement> Values() => new()
    {
        ["aperiodic_exponent"] = JsonSerializer.SerializeToElement(new double?[] { null, 1.5, 1.6, 1.55 }),
        ["aperiodic_offset"] = JsonSerializer.SerializeToElement(new[] { -10d, -10, -10, -10 }),
        ["hai"] = JsonSerializer.SerializeToElement(new double?[] { null, 2, 3 }),
        ["fit_r_squared"] = JsonSerializer.SerializeToElement(new double?[] { null, .99, .98, .99 }),
        ["clean_ratio"] = JsonSerializer.SerializeToElement(new[] { .5, .75, 1, .75 }),
        ["fit_error"] = JsonSerializer.SerializeToElement(new double?[] { null, .01, .02, .01 }),
    };

    private static LiveAnalysisUpdate LiveUpdate()
    {
        var session = Guid.NewGuid();
        var payload = JsonSerializer.SerializeToElement(new
        {
            type = "live_cortical_hai_result", schema_version = "live-cortical-hai-result-v1", algorithm_id = "cortical_hai",
            scientific_identity = "official-cortical-hai-v1", implementation_identity = "cortical-hai-live-window-v1",
            generation = 1, acquisition_session_id = session.ToString("N"), montage_revision = 1, state = "partial", quality = "partial",
            channels = new[] { "Fz-REF", "Pz-REF", "Oz-REF" }, start_sample = 0, end_sample = 7500,
            start_s = 0d, end_s = 30d, time_s = 30d, values = Values(),
            units = new Dictionary<string, string>
            {
                ["aperiodic_exponent"] = "dimensionless", ["aperiodic_offset"] = "log10(V^2/Hz)",
                ["hai"] = "log10_ratio", ["fit_r_squared"] = "ratio", ["clean_ratio"] = "ratio", ["fit_error"] = "log10(V^2/Hz)",
            },
        });
        return new(session, "cortical_hai", 1, "partial", 250, payload, 0, 30,
            "official-cortical-hai-v1", StartSample: 0, EndSample: 7500, MontageRevision: 1, Generation: 1);
    }

    private static StructuredPreviewResponse Full()
    {
        var artifact = new RunArtifact("a", "r", "array", "file.npz", "application/octet-stream", 10, "sha", null,
            new Dictionary<string, int[]>(), DateTimeOffset.UtcNow);
        var windows = new[] { JsonSerializer.SerializeToElement(new { start_s = 0d, end_s = 30d, quality = "partial" }),
            JsonSerializer.SerializeToElement(new { start_s = 5d, end_s = 35d, quality = "partial" }) };
        var arrays = Values().ToDictionary(item => item.Key, item => JsonSerializer.SerializeToElement(new[] { item.Value, item.Value }));
        return new("r", artifact, null, ["Fz", "Pz", "Oz"], new(0, 35), new(0, 35),
            new Dictionary<string, JsonElement>(), new Dictionary<string, JsonElement>(), arrays,
            new Dictionary<string, JsonElement>(), windows, new Dictionary<string, int>(), null, "official-cortical-hai-v1",
            "cortical-hai-runtime-v1-shared-role-signals");
    }

    private sealed class Backend : ILiveAnalysisBackend
    {
        public AcquisitionStateSnapshot State => new(AcquisitionState.Stopped, "", null, DateTimeOffset.UtcNow);
        public AcquisitionStreamMetadata? StreamMetadata => null;
        public LiveMontageSnapshot? LiveMontage => null;
        public double? CurrentElapsedSeconds => null;
        public event EventHandler<LiveAnalysisUpdate>? LiveAnalysisUpdated { add { } remove { } }
        public event EventHandler<AcquisitionFault>? LiveAnalysisFaulted { add { } remove { } }
        public event Action<LiveMontageSnapshot>? LiveMontageChanged { add { } remove { } }
        public Task SetLiveAlgorithmEnabledAsync(string id, bool enabled, JsonElement config, CancellationToken token) => Task.CompletedTask;
    }
}

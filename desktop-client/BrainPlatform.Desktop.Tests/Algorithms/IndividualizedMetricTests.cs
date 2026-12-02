using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Tests.Algorithms;

public sealed class IndividualizedMetricTests
{
    [Theory]
    [InlineData("meditation_feedback")]
    [InlineData("brainbeat_individualized")]
    [InlineData("fatigue_index")]
    public void Projection_preserves_null_and_rejects_prior_disguised_as_measurement(string id)
    {
        var values = IndividualizedMetricProjection.Fields[id].ToDictionary(field => field,
            field => JsonSerializer.SerializeToElement(new double?[] { null }));
        var point = IndividualizedMetricProjection.Read(id, values, 36, 40, "insufficient_data",
            ["Fz", "Pz", "O1", "O2"], Evidence(id, false));
        Assert.All(point.Values.Values, Assert.Null);
        Assert.Contains("虚拟 Oz", point.RoiText);
        values[IndividualizedMetricProjection.Fields[id][0]] = JsonSerializer.SerializeToElement(new[] { 10d });
        Assert.Throws<InvalidOperationException>(() => IndividualizedMetricProjection.Read(id, values, 36, 40,
            "clean", ["Fz", "Pz", "Oz"], Evidence(id, false)));
    }

    [Theory]
    [InlineData("generation")]
    [InlineData("montage")]
    [InlineData("identity")]
    [InlineData("unit")]
    [InlineData("time")]
    [InlineData("epoch")]
    public void Live_contract_rejects_inconsistent_envelope_or_units(string mutation)
    {
        var update = Update();
        Assert.Equal(2d, LiveMetricSeriesResult.Read(update).Values["Fz"]);
        var payload = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(update.Payload)!;
        var key = mutation switch { "generation" => "generation", "montage" => "montage_revision",
            "identity" => "implementation_identity", "unit" => "units", "time" => "time_s", _ => "state_epoch" };
        payload[key] = mutation switch
        {
            "identity" => JsonSerializer.SerializeToElement("old"),
            "unit" => JsonSerializer.SerializeToElement(new { Fz = "Hz", Pz = "ratio", Oz = "ratio" }),
            _ => JsonSerializer.SerializeToElement(99),
        };
        Assert.Throws<InvalidOperationException>(() => LiveMetricSeriesResult.Read(update with
            { Payload = JsonSerializer.SerializeToElement(payload) }));
    }

    [Fact]
    public void Rendering_is_bounded_and_current_invalid_frame_never_reuses_value()
    {
        var model = new IndividualizedMetricPresentation("fatigue_index");
        var point = LiveMetricSeriesResult.Read(Update());
        for (var index = 0; index < 800; index++)
            model.Apply(point with { StartSeconds = index, EndSeconds = index + 4 });
        Assert.Equal(720, model.Points.Count);
        model.Apply(point with { StartSeconds = 800, EndSeconds = 804,
            Values = point.Values.ToDictionary(pair => pair.Key, _ => (double?)null) });
        Assert.All(model.Values, item => Assert.Equal("不可用", item.Value));
        model.Clear();
        Assert.Empty(model.Points);
        Assert.Contains("尚未锁定", model.LockText);

        var fullPoints = new[] { point with { StartSeconds = 40, EndSeconds = 44 }, point with { StartSeconds = 41, EndSeconds = 45 } };
        var fullArrays = IndividualizedMetricProjection.Fields["fatigue_index"].ToDictionary(f => f, _ => JsonSerializer.SerializeToElement(new[] { new[] { 2d }, new[] { 3d } }));
        var fullEvidence = Evidence("fatigue_index", true);
        var fullWindows = fullPoints.Select(p => JsonSerializer.SerializeToElement(new { start_s = p.StartSeconds, end_s = p.EndSeconds, quality = "clean", evidence = fullEvidence })).ToArray();
        var fullArtifact = new BrainPlatform.Desktop.Modules.Algorithms.Contracts.RunArtifact("a", "r", "array", "f.npz", "application/octet-stream", 10, "sha", null, new Dictionary<string, int[]>(), DateTimeOffset.UtcNow);
        var fullResponse = new BrainPlatform.Desktop.Modules.Algorithms.Contracts.StructuredPreviewResponse("r", fullArtifact, null, ["Fz", "Pz", "Oz"], new(40, 45), new(40, 45),
            new Dictionary<string, JsonElement>(), new Dictionary<string, JsonElement>(), fullArrays, new Dictionary<string, JsonElement>(), fullWindows, new Dictionary<string, int>(),
            null, IndividualizedMetricProjection.Version("fatigue_index"), "fatigue-index-runtime-v1");
        model.LoadFull(fullResponse, 44);
        Assert.Equal(2, model.ChartPoints.Count);
        Assert.Equal(44d, model.CursorSeconds);
        Assert.Single(model.Points);

        model.ToggleSeriesCommand.Execute("Fz");
        Assert.DoesNotContain("Fz", model.VisibleSeries);
        Assert.False(model.Values.First(v => v.Key == "Fz").IsVisible);
        model.ToggleSeriesCommand.Execute("Fz");
        Assert.Contains("Fz", model.VisibleSeries);
    }

    [Theory]
    [InlineData("meditation_feedback")]
    [InlineData("brainbeat_individualized")]
    [InlineData("fatigue_index")]
    public void Review_request_uses_fixed_sample_policy_and_explicit_sources(string id)
    {
        var parameters = new ReviewIndividualizedParameters(id);
        parameters.RefreshInputOptions(new("r", "file", ".edf", "now", 200, 60,
            ["Pz-REF", "Oz-REF", "Fz-REF"], "sha"), null);
        var config = parameters.BuildConfig(60, 200, null);
        Assert.Equal(4, config.GetProperty("dynamic_window_s").GetDouble());
        Assert.Equal(1, config.GetProperty("refresh_step_s").GetDouble());
        Assert.Equal(new[] { "Fz-REF", "Pz-REF", "Oz-REF" }, config.GetProperty("channels").EnumerateArray().Select(item => item.GetString()));
    }

    private static JsonElement Evidence(string id, bool locked) => JsonSerializer.SerializeToElement(new
    {
        extensions = new { individualized_state = new
        {
            iapf_locked = locked, iapf_hz = locked ? (double?)10 : null, generation = 1,
            states = IndividualizedMetricProjection.Fields[id].ToDictionary(field => field, _ => locked ? "ready" : "iapf_provisional"),
            diagnostics = new { },
        } },
    });

    private static LiveAnalysisUpdate Update()
    {
        var session = Guid.NewGuid();
        const string id = "fatigue_index";
        var payload = JsonSerializer.SerializeToElement(new
        {
            type = "live_metric_series_result", schema_version = "live-metric-series-v1", algorithm_id = id,
            acquisition_session_id = session.ToString("N"), scientific_identity = IndividualizedMetricProjection.Version(id),
            implementation_identity = "fatigue-index-live-window-v1", state = "ready", quality = "clean",
            montage_revision = 1, generation = 3, state_epoch = 1, start_sample = 9000, end_sample = 9800,
            start_s = 40d, end_s = 44d, time_s = 44d, channels = new[] { "Fz", "Pz", "Oz" },
            values = new { Fz = 2d, Pz = 3d, Oz = 4d }, units = new { Fz = "ratio", Pz = "ratio", Oz = "ratio" },
            series_states = new { Fz = "ready", Pz = "ready", Oz = "ready" }, evidence = Evidence(id, true),
        });
        return new(session, id, 4, "ready", 200, payload, 40, 44, IndividualizedMetricProjection.Version(id),
            StartSample: 9000, EndSample: 9800, MontageRevision: 1, Generation: 3);
    }
}

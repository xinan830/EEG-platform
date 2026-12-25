using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewRbpLinkedWindowRequestTests
{
    [Theory]
    [InlineData("psd")]
    [InlineData("stft")]
    public void Exact_linked_request_preserves_scientific_inputs_and_sets_absolute_window(string algorithmId)
    {
        var source = new AnalysisRunRequest("recording", "official_algorithm", JsonSerializer.SerializeToElement(new
        {
            algorithm_id = algorithmId,
            scientific_version = "current-v1",
            mode = "dynamic",
            channels = new[] { "O1", "O2" },
            channel = "O1",
            preprocessing = new { filter = new { low_hz = 1d, high_hz = 50d, notch_hz = 50d } },
            time = new { start_s = 0d, end_s = 120d },
            dynamic_window_s = 10d,
            refresh_step_s = 1d,
        }), "old-key");

        var linked = ReviewExactLinkedWindowRequest.Create(source, algorithmId, 50, 70,
            algorithmId == "stft" ? "O2" : null);
        var config = linked.Config;

        Assert.Null(linked.IdempotencyKey);
        Assert.Equal(50, config.GetProperty("time").GetProperty("start_s").GetDouble());
        Assert.Equal(70, config.GetProperty("time").GetProperty("end_s").GetDouble());
        Assert.Equal("exact", config.GetProperty("mode").GetString());
        Assert.False(config.TryGetProperty("dynamic_window_s", out _));
        Assert.False(config.TryGetProperty("refresh_step_s", out _));
        Assert.Equal(50, config.GetProperty("preprocessing").GetProperty("filter").GetProperty("notch_hz").GetDouble());
        if (algorithmId == "stft") Assert.Equal("O2", config.GetProperty("channel").GetString());
        else Assert.Equal(new[] { "O1", "O2" }, config.GetProperty("channels").EnumerateArray().Select(item => item.GetString()));
    }

    [Fact]
    public void Exact_linked_request_rejects_wrong_algorithm_and_non_dynamic_config()
    {
        var source = new AnalysisRunRequest("recording", "official_algorithm", JsonSerializer.SerializeToElement(new
        {
            algorithm_id = "stft", mode = "static", refresh_step_s = 1d,
        }));

        Assert.Throws<InvalidOperationException>(() => ReviewExactLinkedWindowRequest.Create(source, "stft", 50, 70));
    }

    [Fact]
    public void Exact_linked_request_changes_only_absolute_time_and_window_schedule()
    {
        using var document = JsonDocument.Parse("""
            {
              "algorithm_id":"rbp","mode":"dynamic","channel":"O1-AVG","channels":["O1-AVG","O2-AVG"],
              "time":{"start_s":0,"end_s":300},"dynamic_window_s":10,"refresh_step_s":1,
              "notch_hz":50,"analysis_montage_id":"average-reference",
              "preprocessing":{"enabled":true,"reference":"average"}
            }
            """);
        var source = new AnalysisRunRequest("recording", "official_algorithm", document.RootElement, "stable-key");

        var linked = ReviewExactLinkedWindowRequest.Create(source, "rbp", 50, 90);

        Assert.Null(linked.IdempotencyKey);
        Assert.Equal("O1-AVG", linked.Config.GetProperty("channel").GetString());
        Assert.Equal("average-reference", linked.Config.GetProperty("analysis_montage_id").GetString());
        Assert.Equal(50, linked.Config.GetProperty("notch_hz").GetDouble());
        Assert.True(linked.Config.GetProperty("preprocessing").GetProperty("enabled").GetBoolean());
        Assert.Equal(new[] { "O1-AVG", "O2-AVG" }, linked.Config.GetProperty("channels").EnumerateArray()
            .Select(channel => channel.GetString()).ToArray());
        Assert.Equal(50, linked.Config.GetProperty("time").GetProperty("start_s").GetDouble());
        Assert.Equal(90, linked.Config.GetProperty("time").GetProperty("end_s").GetDouble());
        Assert.Equal("exact", linked.Config.GetProperty("mode").GetString());
        Assert.False(linked.Config.TryGetProperty("dynamic_window_s", out _));
        Assert.False(linked.Config.TryGetProperty("refresh_step_s", out _));
        Assert.Equal(0, source.Config.GetProperty("time").GetProperty("start_s").GetDouble());
        Assert.Equal(10, source.Config.GetProperty("dynamic_window_s").GetDouble());
    }

    [Theory]
    [InlineData(double.NaN, 20)]
    [InlineData(20, 20)]
    [InlineData(-1, 20)]
    [InlineData(50, 53.998)]
    public void Invalid_linked_interval_is_rejected(double startSeconds, double endSeconds)
    {
        using var document = JsonDocument.Parse("{\"algorithm_id\":\"rbp\",\"mode\":\"dynamic\"}");
        var source = new AnalysisRunRequest("recording", "official_algorithm", document.RootElement);

        Assert.Throws<ArgumentOutOfRangeException>(() =>
            ReviewExactLinkedWindowRequest.Create(source, "rbp", startSeconds, endSeconds));
    }
}

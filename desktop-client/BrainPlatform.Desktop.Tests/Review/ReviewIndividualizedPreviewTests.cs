using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Individualized;
using BrainPlatform.Desktop.Modules.Review.Analysis;

namespace BrainPlatform.Desktop.Tests.Review;

public sealed partial class RecordingReviewViewModelTests
{
    [Theory]
    [InlineData("meditation_feedback")]
    [InlineData("brainbeat_individualized")]
    [InlineData("fatigue_index")]
    public async Task Individualized_review_preview_renders_values_before_full_run_and_clears_missing_window(string id)
    {
        var catalog = new RecordingMontageCatalogResult(null, AcquisitionMontageStatus.MissingSnapshot,
            new RawSignalViewDefinition(["Fz", "Pz", "Oz"]), [], []);
        await using var model = new RecordingReviewViewModel(new FakeReader(Manifest(Configuration()), 100), catalog);
        var panel = ReviewAlgorithmPanels.Create(model, model.WorkspaceMontageSelection)[id];
        var presentation = Assert.IsType<IndividualizedMetricPresentation>(panel.Presentation);
        var fields = IndividualizedMetricProjection.Fields[id];
        var evidence = JsonSerializer.SerializeToElement(new
        {
            extensions = new { individualized_state = new
            {
                iapf_locked = true, iapf_hz = 10d, generation = 1,
                states = fields.ToDictionary(field => field, _ => "ready"), diagnostics = new { },
            } },
        });
        var provenance = JsonSerializer.SerializeToElement(new
        {
            scientific_pipeline = new { electrode_roles = new { source_channels = new[] { "Fz", "Pz", "Oz" } } },
        });
        var arrays = fields.ToDictionary(field => field, _ => JsonSerializer.SerializeToElement(new[] { 2d }));
        var response = new WindowPreviewResponse("preview", "recording", 9000, 45, "available", [], null, false,
            null, null, null, null, arrays, null, IndividualizedMetricProjection.Version(id), "current",
            Evidence: evidence, Provenance: provenance, WindowStartSeconds: 41, WindowEndSeconds: 45);

        panel.Apply(response, 45);
        Assert.False(presentation.IsFullRun);
        Assert.All(Assert.Single(presentation.Points).Values.Values, value => Assert.Equal(2d, value));
        Assert.All(presentation.Values, value => Assert.Equal("就绪", value.State));
        Assert.Equal("Fz + Pz + Oz", presentation.RoiText);

        panel.Apply(response with { CursorSeconds = 44 }, 44);
        Assert.Empty(presentation.Points);
        panel.Apply(response with { Arrays = null, CursorSeconds = 46 }, 46);
        Assert.Empty(presentation.Values);
        panel.Apply(response, 45);
        panel.Apply(null, 45);
        Assert.Empty(presentation.Points);
    }
}

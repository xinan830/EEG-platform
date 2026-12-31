namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewDisplaySamplingTests
{
    [Fact]
    public async Task Changes_only_the_display_grid_and_reuses_cached_samples_on_zoom()
    {
        using var reader = new ControlledReviewReader(completeImmediately: true, samplingRateHz: 1000);
        await using var model = new RecordingReviewViewModel(reader, ControlledReviewReader.Catalog);
        await model.InitializeAsync();
        var original = Assert.IsType<RecordingReviewFrame>(model.CurrentFrame);
        Assert.Equal(1000, original.SamplingRateHz);
        Assert.Equal(new[] { 1000, 125, 250, 500 }, model.DisplaySamplingOptions.Select(option => option.RateHz));
        await model.SeekAsync(3.125);

        await model.ApplyDisplaySamplingRateAsync(250);
        var simplified = Assert.IsType<RecordingReviewFrame>(model.CurrentFrame);
        Assert.Equal(250, simplified.SamplingRateHz);
        Assert.Equal(1000, model.SamplingRateHz);
        Assert.Equal(3.125, model.PositionSeconds);
        var points = ReviewSampleMarkerProjection.Build(simplified, 0);
        Assert.Equal(0.004, points.XSeconds[51] - points.XSeconds[50], 9);

        var reads = reader.TotalReads;
        await model.SetVisibleDurationAsync(0.25);
        Assert.Equal(reads, reader.TotalReads);
        Assert.Same(simplified, model.CurrentFrame);
        await model.ApplyDisplaySamplingRateAsync(1000);
        Assert.Same(original, model.CurrentFrame);
        Assert.Equal(3.125, model.PositionSeconds);
        Assert.Equal(reads, reader.TotalReads);
    }

    [Fact]
    public async Task Superseded_display_rate_cannot_replace_the_latest_frame()
    {
        using var reader = new ControlledReviewReader(samplingRateHz: 1000);
        var catalog = ControlledReviewReader.Catalog;
        await using var session = new RecordingReviewSession(reader, catalog,
            ReviewMontageSelectionFixture.Create(reader, catalog), 10);
        await session.InitializeAsync();
        var obsolete = session.SetDisplaySamplingRateAsync(250, 95, 100);
        var first = await reader.NextReadAsync();
        var latest = session.SetDisplaySamplingRateAsync(500, 95, 100);
        var second = await reader.NextReadAsync();
        Assert.True(first.Token.IsCancellationRequested);
        second.Complete();
        await latest;
        var published = session.CurrentFrame;
        first.Complete();
        await obsolete;

        Assert.Same(published, session.CurrentFrame);
        Assert.Equal(500, published!.SamplingRateHz);
        Assert.Equal(100, session.PositionSeconds);
    }
}

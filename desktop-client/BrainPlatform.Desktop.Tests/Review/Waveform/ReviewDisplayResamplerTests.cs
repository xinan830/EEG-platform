namespace BrainPlatform.Desktop.Tests.Review;

public sealed class ReviewDisplayResamplerTests
{
    [Theory]
    [InlineData(1000)]
    [InlineData(512)]
    public void Keeps_low_frequency_and_rejects_alias_on_a_fixed_250_hz_grid(int sourceRate)
    {
        const int displayRate = 250;
        var samples = Enumerable.Range(0, 4 * sourceRate).Select(i =>
            Math.Sin(2 * Math.PI * 20 * i / sourceRate) + Math.Sin(2 * Math.PI * 175 * i / sourceRate)).ToArray();
        var resampler = new ReviewDisplayResampler(sourceRate, displayRate);

        var output = Assert.Single(resampler.Resample([Segment(1000, samples)], 1000, samples.Length, 0, 1000, default));
        Assert.Equal(0, output.FirstSampleCounter);
        Assert.Equal(1000, output.SampleCount);
        var actual = output.Channels[0].Values;
        var maximumError = Enumerable.Range(100, 800)
            .Max(i => Math.Abs(actual[i] - Math.Sin(2 * Math.PI * 20 * i / displayRate)));
        Assert.InRange(maximumError, 0, 0.001);
    }

    [Fact]
    public void Overlapping_windows_and_contiguous_source_chunks_share_one_sample_phase()
    {
        const int rate = 512;
        var samples = Enumerable.Range(0, 2048).Select(i => Math.Cos(2 * Math.PI * 32 * i / rate)).ToArray();
        var resampler = new ReviewDisplayResampler(rate, 250);
        var reference = Assert.Single(resampler.Resample([Segment(8000, samples)], 8000, samples.Length, 0, 1000, default));
        var window = Assert.Single(resampler.Resample(
            [Segment(8500, samples[500..900]), Segment(8900, samples[900..1450])],
            8000, samples.Length, 310, 650, default));

        Assert.Equal(310, window.FirstSampleCounter);
        Assert.Equal(reference.Channels[0].Values[310..650], window.Channels[0].Values);
        var frame = new RecordingReviewFrame(Guid.NewGuid(), 0, 250, 310, 1.239, 2.6, "REF",
            [window], ["F3"], "fixture", UsesRecordingRelativeSampleCounters: true);
        var markers = ReviewSampleMarkerProjection.Build(frame, 0);
        Assert.Equal(1.24, markers.XSeconds[0]);
        Assert.Equal(0.004, markers.XSeconds[1] - markers.XSeconds[0], 9);
        Assert.Equal(markers.XSeconds, ReviewWaveformTraceProjection.Build(frame, 0, 0, 1).X);
    }

    [Fact]
    public void Missing_and_invalid_source_samples_do_not_cross_into_the_display()
    {
        var first = Enumerable.Repeat(2e-6, 2000).ToArray();
        first[1000] = double.NaN;
        var second = Enumerable.Repeat(7e-6, 1950).ToArray();
        var resampler = new ReviewDisplayResampler(1000, 250);
        var output = resampler.Resample([Segment(0, first), Segment(2050, second)], 0, 4000, 0, 1000, default);

        Assert.Equal(2, output.Count);
        Assert.Equal(513, output[1].FirstSampleCounter);
        Assert.True(double.IsNaN(output[0].Channels[0].Values[250]));
        Assert.True(double.IsNaN(output[0].Channels[0].Values[^1]));
        Assert.True(double.IsNaN(output[1].Channels[0].Values[0]));
        Assert.Equal(2e-6, output[0].Channels[0].Values[0], 12);
        Assert.Equal(7e-6, output[1].Channels[0].Values[^1], 12);
    }

    private static ProjectedMontageSegment Segment(long start, double[] values) =>
        new(start, values.Length, [new ProjectedMontageChannel("F3", values)]);
}

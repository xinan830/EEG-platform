namespace BrainPlatform.Desktop.Modules.Review.Waveform;

internal sealed record ReviewWaveformTracePoints(IReadOnlyList<double> X, IReadOnlyList<double> Y);

/// <summary>Plots each sample of the selected display grid in recording time and scaled screen units.</summary>
internal static class ReviewWaveformTraceProjection
{
    internal static ReviewWaveformTracePoints Build(
        RecordingReviewFrame frame, int traceIndex, double baseline, double displayScale)
    {
        var count = frame.Segments.Sum(segment => segment.SampleCount);
        var x = new List<double>(count);
        var y = new List<double>(count);
        long? previousEndCounter = null;
        foreach (var segment in frame.Segments)
        {
            if (traceIndex >= segment.Channels.Count) continue;
            if (previousEndCounter is { } end && segment.FirstSampleCounter > end)
                AppendGap(x, y, frame.GetSampleTimeSeconds(end));

            var values = segment.Channels[traceIndex].Values;
            for (var index = 0; index < values.Length; index++)
            {
                var time = frame.GetSampleTimeSeconds(segment.FirstSampleCounter + index);
                var value = values[index];
                if (!double.IsFinite(value))
                {
                    AppendGap(x, y, time);
                    continue;
                }
                x.Add(time);
                y.Add(baseline + value * 1_000_000d * displayScale);
            }
            previousEndCounter = segment.FirstSampleCounter + segment.SampleCount;
        }
        return new ReviewWaveformTracePoints(x, y);
    }

    private static void AppendGap(List<double> x, List<double> y, double seconds)
    {
        if (y.Count > 0 && double.IsNaN(y[^1])) return;
        x.Add(seconds);
        y.Add(double.NaN);
    }

}

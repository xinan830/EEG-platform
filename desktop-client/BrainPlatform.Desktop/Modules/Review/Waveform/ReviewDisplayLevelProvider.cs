using BrainPlatform.Desktop.Modules.Review.Cache;

namespace BrainPlatform.Desktop.Modules.Review.Waveform;

/// <summary>
/// A chart-only frame. Its traces are already reduced extrema in recording
/// time; it is never used as an input to filtering, montage projection, or an
/// algorithm run.
/// </summary>
internal sealed record ReviewDisplayFrame(
    Guid RecordingSessionId,
    long Revision,
    double WindowStartSeconds,
    double WindowEndSeconds,
    IReadOnlyList<string> OutputChannelNames,
    IReadOnlyList<ReviewDisplayTracePoints> Traces,
    IReadOnlyList<string>? OutputChannelColors,
    string SourceRevision);

/// <summary>
/// Reads a complete persistent display level for the specified recording sample range.
/// </summary>
internal sealed class ReviewDisplayLevelProvider
{
    private readonly ReviewDisplayLevelReader reader;

    public ReviewDisplayLevelProvider(ReviewDisplayLevelReader? reader = null) =>
        this.reader = reader ?? new ReviewDisplayLevelReader();

    public async Task<ReviewDisplayFrame?> TryReadAsync(
        RecordingReviewFrame frame,
        ReviewDisplayLevel level,
        long firstSampleCounter,
        long sampleCount,
        double viewportStartSeconds,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(frame);
        if (sampleCount <= 0) return null;
        var recordingStartSeconds = viewportStartSeconds - firstSampleCounter / (double)frame.SamplingRateHz;

        var traces = new ReviewDisplayTracePoints[frame.OutputChannelNames.Count];
        for (var channelIndex = 0; channelIndex < traces.Length; channelIndex++)
        {
            var result = await reader.TryReadAsync(
                level, channelIndex, firstSampleCounter, sampleCount, cancellationToken);
            if (result is null) return null;
            traces[channelIndex] = ReviewDisplayLevelTraceProjection.Build(
                level, result.Chunks, recordingStartSeconds);
        }

        return new ReviewDisplayFrame(
            frame.RecordingSessionId,
            frame.Revision,
            viewportStartSeconds,
            viewportStartSeconds + sampleCount / (double)frame.SamplingRateHz,
            frame.OutputChannelNames,
            traces,
            frame.OutputChannelColors,
            frame.SourceRevision);
    }
}

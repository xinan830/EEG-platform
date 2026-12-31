using System.Collections.Concurrent;
using BrainPlatform.Desktop.Modules.Review.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Playback;

public sealed partial class RecordingReviewSession
{
    private readonly ConcurrentDictionary<int, ReviewDisplayResampler> displayResamplers = new();
    private int? displaySamplingRateHz;

    internal int DisplaySamplingRateHz => displaySamplingRateHz ?? reader.Manifest.SamplingRateHz;

    internal Task SetDisplaySamplingRateAsync(int rateHz, double viewportStartSeconds, double positionSeconds)
    {
        ThrowIfDisposed();
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(rateHz);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(rateHz, reader.Manifest.SamplingRateHz);
        if (DisplaySamplingRateHz == rateHz) return Task.CompletedTask;
        displaySamplingRateHz = rateHz;
        return LoadViewportAsync(viewportStartSeconds, positionSeconds);
    }

    /// <summary>Loads bounded native data and returns projected display samples at the requested display rate.</summary>
    private async Task<(ReviewSourceLoadResult Source, IReadOnlyList<ProjectedMontageSegment> Segments)> LoadProjectedSourceAsync(
        double startSeconds, double endSeconds, int rateHz, MontageProfile? montage,
        RecordingReviewFilterSettings settings, CancellationToken token,
        Action<ReviewPreparationState>? progress = null)
    {
        var sourceRateHz = reader.Manifest.SamplingRateHz;
        var resampling = rateHz != sourceRateHz;
        var halo = resampling ? ReviewDisplayResampler.ContextSamples(sourceRateHz, rateHz) / (double)sourceRateHz : 0;
        var source = await sourceLoader.LoadAsync(
            Math.Max(0, startSeconds - halo), Math.Min(DurationSeconds, endSeconds + halo), settings, token, progress);

        IReadOnlyList<ProjectedMontageSegment> Project()
        {
            var projected = MontageDisplayProjector.Project(source.Window, reader.Manifest, montage);
            if (!resampling) return projected;
            var resampler = displayResamplers.GetOrAdd(rateHz, rate => new ReviewDisplayResampler(sourceRateHz, rate));
            var firstCounter = reader.FirstSampleCounter;
            return resampler.Resample(projected, firstCounter, checked(reader.LastSampleCounter - firstCounter + 1),
                ReviewDisplayResampler.CounterAtOrAfter(startSeconds, rateHz),
                ReviewDisplayResampler.CounterAtOrAfter(endSeconds, rateHz), token);
        }

        return (source, SynchronizationContext.Current is null ? Project() : await Task.Run(Project, token));
    }
}

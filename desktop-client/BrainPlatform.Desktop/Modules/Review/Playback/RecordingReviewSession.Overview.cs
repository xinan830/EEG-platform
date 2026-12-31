using System.Runtime.CompilerServices;
using BrainPlatform.Desktop.Modules.Review.Waveform;

namespace BrainPlatform.Desktop.Modules.Review.Playback;

public sealed partial class RecordingReviewSession
{
    private const int OverviewPlotWidth = 1_000;
    private const int MaximumOverviewBlockSeconds = 30;
    private const int MaximumOverviewBlockValues = 1_000_000;
    private readonly ReviewDisplayLevelProvider displayLevelProvider = new();
    private readonly ReviewDisplayLevelPublisher displayLevelPublisher = new(
        new ReviewDisplayLevelChunkCache(), new ReviewDisplayLevelIndex());

    /// <summary>Builds or reuses a recording-wide display summary without creating a recording-wide signal window.</summary>
    internal async Task<ReviewDisplayFrame?> BuildWaveformOverviewAsync(
        RecordingReviewFrame referenceFrame, IProgress<double>? progress, CancellationToken cancellationToken)
    {
        ThrowIfDisposed();
        if (referenceFrame.HasTemporaryMontage || referenceFrame.OutputChannelNames.Count == 0 ||
            referenceFrame.DisplaySourceIdentity is not { Length: > 0 } sourceIdentity) return null;

        var metadata = reader.Metadata;
        var montage = SelectedViewingMontage;
        var settings = filterSettings;
        using var load = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token, cancellationToken);
        var token = load.Token;
        var rate = referenceFrame.SamplingRateHz;
        var resampled = rate != metadata.SamplingRateHz;
        var firstCounter = resampled ? 0 : metadata.FirstSampleCounter;
        var sampleCount = resampled ? ReviewDisplayResampler.CounterAtOrAfter(metadata.DurationSeconds, rate)
            : checked(metadata.LastSampleCounter - metadata.FirstSampleCounter + 1);
        var sourceFingerprint = $"{sourceIdentity}|{metadata.Revision}";
        if (resampled) sourceFingerprint = $"{sourceFingerprint}|{ReviewDisplayResampler.MethodRevision}";
        var level = ReviewDisplayLevelSelector.Select(metadata.DurationSeconds, rate,
            OverviewPlotWidth, referenceFrame.OutputChannelNames.Count, sourceFingerprint);

        var cached = await ReadOverviewAsync().ConfigureAwait(false);
        if (cached is not null) return cached;

        var nativeBlockSamples = Math.Min((long)MaximumOverviewBlockSeconds * metadata.SamplingRateHz,
            MaximumOverviewBlockValues / Math.Max(1, metadata.Manifest.Channels.Count));
        var blockSamples = Math.Max(1, nativeBlockSamples * rate / metadata.SamplingRateHz);
        await displayLevelPublisher.PublishAllChannelsFromSourceAsync(level, ReadBlocksAsync(token), token)
            .ConfigureAwait(false);
        return await ReadOverviewAsync().ConfigureAwait(false);

        async Task<ReviewDisplayFrame?> ReadOverviewAsync()
        {
            var frame = await displayLevelProvider.TryReadAsync(referenceFrame, level, firstCounter,
                sampleCount, 0, token).ConfigureAwait(false);
            return frame is null ? null : frame with { WindowEndSeconds = metadata.DurationSeconds };
        }

        async IAsyncEnumerable<ReviewDisplayLevelSourceChunk> ReadBlocksAsync(
            [EnumeratorCancellation] CancellationToken readToken)
        {
            var blockIndex = 0;
            for (long offset = 0; offset < sampleCount; offset += blockSamples)
            {
                readToken.ThrowIfCancellationRequested();
                var count = (int)Math.Min(blockSamples, sampleCount - offset);
                var (source, projected) = await LoadProjectedSourceAsync(offset / (double)rate,
                    Math.Min(metadata.DurationSeconds, (offset + count) / (double)rate),
                    rate, montage, settings, readToken).ConfigureAwait(false);
                if (!string.Equals(GetDisplaySourceIdentity(montage, settings, source), sourceIdentity, StringComparison.Ordinal))
                    throw new InvalidOperationException("全段预览的波形来源发生变化，请重新打开。");
                if (projected.Any(segment => !segment.Channels.Select(channel => channel.Label)
                        .SequenceEqual(referenceFrame.OutputChannelNames, StringComparer.Ordinal)))
                    throw new InvalidOperationException("全段预览的通道顺序和当前波形不一致。");
                yield return new ReviewDisplayLevelSourceChunk(level.SourceFingerprint, blockIndex++,
                    firstCounter + offset, count, projected);
                if (progress is not null && (offset + count == sampleCount ||
                    (offset + count) * 100d / sampleCount - Math.Floor(offset * 100d / sampleCount) >= 1))
                    progress.Report((offset + count) / (double)sampleCount);
            }
        }
    }

    private string GetDisplaySourceIdentity(
        MontageProfile? montage, RecordingReviewFilterSettings settings, ReviewSourceLoadResult source) =>
        source.FilterUnavailable || source.FilterContract is null
            ? ReviewDisplaySourceIdentity.CreateRaw(reader.Manifest, montage)
            : ReviewDisplaySourceIdentity.CreateFiltered(reader.Manifest, montage, settings, source.FilterContract);
}

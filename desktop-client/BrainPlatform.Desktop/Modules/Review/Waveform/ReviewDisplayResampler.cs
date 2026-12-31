namespace BrainPlatform.Desktop.Modules.Review.Waveform;

/// <summary>Band-limited display resampling on a grid anchored at recording second zero.</summary>
internal sealed class ReviewDisplayResampler
{
    internal const string MethodRevision = "blackman-sinc-v1";
    private const int HalfWidthInOutputSamples = 32;
    private const double CutoffFractionOfOutputRate = 0.45;
    private readonly int up;
    private readonly int down;
    private readonly int radius;
    private readonly double[][] phaseWeights;

    public ReviewDisplayResampler(int sourceRateHz, int displayRateHz)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(displayRateHz);
        ArgumentOutOfRangeException.ThrowIfLessThanOrEqual(sourceRateHz, displayRateHz);
        var divisor = GreatestCommonDivisor(sourceRateHz, displayRateHz);
        up = displayRateHz / divisor;
        down = sourceRateHz / divisor;
        radius = ContextSamples(sourceRateHz, displayRateHz) - 2;
        var cutoff = CutoffFractionOfOutputRate * displayRateHz / sourceRateHz;
        phaseWeights = Enumerable.Range(0, up).Select(phase => BuildWeights(phase / (double)up, cutoff)).ToArray();
    }

    public static int ContextSamples(int sourceRateHz, int displayRateHz) =>
        checked((int)Math.Ceiling((double)HalfWidthInOutputSamples * sourceRateHz / displayRateHz) + 2);

    public static long CounterAtOrAfter(double seconds, int samplingRateHz) =>
        Math.Max(0, checked((long)Math.Ceiling(Math.BitDecrement(seconds * samplingRateHz))));

    public IReadOnlyList<ProjectedMontageSegment> Resample(
        IReadOnlyList<ProjectedMontageSegment> source, long firstNativeCounter, long nativeSampleCount,
        long firstOutputCounter, long endOutputCounter, CancellationToken token)
    {
        var output = new List<ProjectedMontageSegment>();
        for (var start = 0; start < source.Count;)
        {
            token.ThrowIfCancellationRequested();
            // Reader and filter blocks are transport boundaries. Join adjacent
            // blocks before applying the kernel so it only stops at real gaps.
            var end = start + 1;
            var first = source[start];
            var runStart = first.FirstSampleCounter - firstNativeCounter;
            var runEnd = runStart + first.SampleCount;
            while (end < source.Count)
            {
                var nextStart = source[end].FirstSampleCounter - firstNativeCounter;
                if (nextStart < runEnd)
                    throw new InvalidOperationException("显示波形的源样本区间重叠，无法安全重采样。");
                if (nextStart != runEnd) break;
                runEnd += source[end++].SampleCount;
            }

            var firstOutput = Math.Max(firstOutputCounter, ToOutputCounter(runStart));
            var lastOutput = Math.Min(endOutputCounter, ToOutputCounter(runEnd));
            if (lastOutput > firstOutput)
            {
                var count = checked((int)(lastOutput - firstOutput));
                var channels = new ProjectedMontageChannel[first.Channels.Count];
                for (var channel = 0; channel < channels.Length; channel++)
                {
                    var values = ReadContiguousChannel(source, start, end, channel, checked((int)(runEnd - runStart)));
                    var projected = new double[count];
                    for (var i = 0; i < count; i++)
                    {
                        if ((i & 255) == 0) token.ThrowIfCancellationRequested();
                        var counter = checked((firstOutput + i) * down);
                        var center = counter / up - runStart;
                        projected[i] = Convolve(values, center, phaseWeights[counter % up],
                            runStart == 0, runEnd == nativeSampleCount);
                    }
                    channels[channel] = new ProjectedMontageChannel(first.Channels[channel].Label, projected);
                }
                output.Add(new ProjectedMontageSegment(firstOutput, count, channels));
            }
            start = end;
        }
        return output;
    }

    private long ToOutputCounter(long sourceOffset) =>
        checked((sourceOffset * up + down - 1) / down);

    private static double[] ReadContiguousChannel(IReadOnlyList<ProjectedMontageSegment> source,
        int start, int end, int channel, int sampleCount)
    {
        if (end == start + 1) return source[start].Channels[channel].Values;
        var joined = new double[sampleCount];
        var offset = 0;
        for (var i = start; i < end; i++)
        {
            var values = source[i].Channels[channel].Values;
            values.CopyTo(joined, offset);
            offset += values.Length;
        }
        return joined;
    }

    private double Convolve(double[] samples, long center, double[] weights, bool canPadLeft, bool canPadRight)
    {
        var start = checked((int)center - radius);
        var end = start + weights.Length;
        if (start < 0 && !canPadLeft || end > samples.Length && !canPadRight) return double.NaN;
        var sum = 0d;
        for (var i = 0; i < weights.Length; i++)
        {
            var offset = Math.Clamp(start + i, 0, samples.Length - 1);
            var sample = samples[offset];
            if (!double.IsFinite(sample)) return double.NaN;
            sum += sample * weights[i];
        }
        return sum;
    }

    private double[] BuildWeights(double fraction, double cutoff)
    {
        // A Blackman-windowed sinc has a symmetric, low-ripple impulse response.
        // Normalize each rational phase so a constant signal has unit gain.
        var weights = new double[2 * radius + 1];
        for (var i = 0; i < weights.Length; i++)
        {
            var distance = i - radius - fraction;
            var angle = Math.PI * distance / (radius + 1);
            var window = 0.42 + 0.5 * Math.Cos(angle) + 0.08 * Math.Cos(2 * angle);
            var sinc = distance == 0 ? 2 * cutoff : Math.Sin(2 * Math.PI * cutoff * distance) / (Math.PI * distance);
            weights[i] = window * sinc;
        }
        var gain = weights.Sum();
        for (var i = 0; i < weights.Length; i++) weights[i] /= gain;
        return weights;
    }

    private static int GreatestCommonDivisor(int left, int right)
    {
        while (right != 0) (left, right) = (right, left % right);
        return left;
    }
}

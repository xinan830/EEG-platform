using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Review.Quality;

public enum QualityMetric { Line, Peak, Rms, Flat, Missing, Reject, Coverage }
public enum QualityScope { Raw, Processed, Change }

public sealed record QualityScale(QualityMetric Metric, string Title, string Unit, double Low, double High, double? Limit = null)
{
    public static IReadOnlyList<QualityScale> All { get; } =
    [
        new(QualityMetric.Line, "50 Hz 工频", "dB", -6, 18, 12),
        new(QualityMetric.Peak, "峰峰值", "µV", 0, 200, 100),
        new(QualityMetric.Rms, "均方根 RMS", "µV", 0, 60, 30),
        new(QualityMetric.Flat, "平直", "%", 0, 100),
        new(QualityMetric.Missing, "缺失", "%", 0, 100),
        new(QualityMetric.Reject, "坏段拒收", "%", 0, 100),
        new(QualityMetric.Coverage, "覆盖率", "%", 0, 100, 100),
    ];

    public static readonly string[] Levels = ["#DBF3F1","#9BD9D6","#49B5AF","#267E96","#224882"];
    public static readonly string[] Changes = ["#215FB0","#92C3ED","#ECEFF4","#FFC388","#BB521F"];
    public const string MissingColor = "#CBD0D9";

    // Preserve a single scale for both maps and all corresponding windows, expanding for large offsets.
    public QualityScale Fit(IReadOnlyList<SignalQualityChannelSummaryDto> channels)
    {
        if (Metric is not (QualityMetric.Line or QualityMetric.Peak or QualityMetric.Rms)) return this;
        var low = Low;
        var high = High;
        var limit = Limit!.Value;
        void Include(double? value)
        {
            if (value is not double n || !double.IsFinite(n)) return;
            low = Math.Min(low, n);
            high = Math.Max(high, n);
        }
        foreach (var ch in channels)
        {
            Include(ChannelValue(ch, false));
            Include(ChannelValue(ch, true));
            foreach (var w in ch.Windows)
            {
                Include(Value(w, QualityScope.Raw));
                Include(Value(w, QualityScope.Processed));
                if (Value(w, QualityScope.Change) is double d) limit = Math.Max(limit, Math.Abs(d));
            }
        }
        return this with { Low = Math.Floor(low), High = Math.Ceiling(high), Limit = Math.Ceiling(limit) };
    }

    private static string[] Ramp(string[] stops)
    {
        var colors = stops.Select(s => (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString(s)).ToArray();
        return Enumerable.Range(0, 129).Select(i =>
        {
            var k = Math.Min(i / 32, 3);
            var from = colors[k];
            var to = colors[k + 1];
            int Mix(byte a, byte b) => (int)Math.Round(a + (b - a) * (i / 32d - k));
            return $"#{Mix(from.R, to.R):X2}{Mix(from.G, to.G):X2}{Mix(from.B, to.B):X2}";
        }).ToArray();
    }

    private static readonly string[] LevelRamp = Ramp(Levels);
    private static readonly string[] ChangeRamp = Ramp(Changes);

    public string Color(double? value, bool change = false)
    {
        if (value is not double v || !double.IsFinite(v)) return MissingColor;
        var t = change ? .5 + .5 * v / Limit!.Value : (v - Low) / (High - Low);
        return (change ? ChangeRamp : LevelRamp)[(int)Math.Round(Math.Clamp(t, 0, 1) * 128)];
    }

    public double? ChannelValue(SignalQualityChannelSummaryDto ch, bool after) => Metric switch
    {
        QualityMetric.Line => after ? ch.ProcessedLineNoiseDb : ch.RawLineNoiseDb,
        QualityMetric.Peak => after ? ch.ProcessedMaxPtpUv : ch.RawMaxPtpUv,
        QualityMetric.Rms => after ? ch.ProcessedRmsUv : ch.RawRmsUv,
        QualityMetric.Flat => (after ? ch.ProcessedFlatlineRatio : ch.FlatlineRatio) * 100,
        QualityMetric.Missing => (after ? ch.ProcessedMissingRatio : ch.MissingRatio) * 100,
        QualityMetric.Reject => after ? ch.RejectedRatio * 100 : null,
        _ => (after ? ch.EffectiveCoverageRatio : ch.RawCoverageRatio) * 100,
    };

    public double? Value(SignalQualityWindowCellDto w, QualityScope scope)
    {
        if (scope == QualityScope.Change)
            return Metric switch
            {
                QualityMetric.Line => w.LineNoiseDeltaDb,
                QualityMetric.Peak => w.PtpDeltaUv,
                QualityMetric.Rms => w.RmsDeltaUv,
                QualityMetric.Coverage => w.CoverageDeltaPp,
                _ => null,
            };
        bool after = scope == QualityScope.Processed;
        return Metric switch
        {
            QualityMetric.Line => after ? w.ProcessedLineNoiseDb : w.RawLineNoiseDb,
            QualityMetric.Peak => after ? w.ProcessedPtpUv : w.RawPtpUv,
            QualityMetric.Rms => after ? w.ProcessedRmsUv : w.RawRmsUv,
            QualityMetric.Flat => (after ? w.ProcessedFlatline : w.RawPtpUv is null ? null : w.Flatline)
                                  switch { true => 100, false => 0, _ => null },
            QualityMetric.Missing => (after ? w.ProcessedMissingRatio : w.MissingRatio) * 100,
            QualityMetric.Reject => after ? w.RejectedRatio * 100 : null,
            _ => (after ? w.CoverageRatio : 1 - w.MissingRatio) * 100,
        };
    }

    public string Describe(SignalQualityWindowCellDto w, QualityScope scope)
    {
        var reason = Metric == QualityMetric.Line
            ? scope == QualityScope.Raw ? w.RawLineNoiseReason : w.ProcessedLineNoiseReason ?? w.RawLineNoiseReason
            : scope == QualityScope.Raw ? null : w.ComparisonReason;
        var unit = Metric == QualityMetric.Coverage && scope == QualityScope.Change ? "个百分点" : Unit;
        return Value(w, scope) is double v ? $"{v:0.##} {unit}" :
            SignalQualityFormatting.TranslateReason(reason ?? "INSUFFICIENT_SAMPLES");
    }
}

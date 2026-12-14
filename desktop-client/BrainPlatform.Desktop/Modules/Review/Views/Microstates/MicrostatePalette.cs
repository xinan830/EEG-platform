using System.Windows.Media;

namespace BrainPlatform.Desktop.Modules.Review.Views.Microstates;

/// <summary>Shared categorical colors and bipolar RdBu colormap for EEG microstates.</summary>
public static class MicrostatePalette
{
    private static readonly Color[] ClassColors =
    [
        Color.FromRgb(239, 68, 68),   // MS1: Red
        Color.FromRgb(59, 130, 246),  // MS2: Blue
        Color.FromRgb(16, 185, 129),  // MS3: Green
        Color.FromRgb(245, 158, 11),  // MS4: Amber
        Color.FromRgb(139, 92, 246),  // MS5: Violet
        Color.FromRgb(236, 72, 153),  // MS6: Pink
        Color.FromRgb(6, 182, 212),   // MS7: Cyan
    ];

    private static readonly (double Stop, (byte R, byte G, byte B) Color)[] RdBuStops =
    [
        (0.00, (33, 102, 172)),   // #2166AC
        (0.25, (146, 197, 222)),  // #92C5DE
        (0.50, (247, 247, 247)),  // #F7F7F7
        (0.75, (244, 165, 130)),  // #F4A582
        (1.00, (178, 24, 43)),    // #B2182B
    ];

    public static Color GetStateColor(int stateIndex, string? colorHex = null)
    {
        if (!string.IsNullOrWhiteSpace(colorHex))
        {
            try
            {
                if (ColorConverter.ConvertFromString(colorHex) is Color parsed)
                    return parsed;
            }
            catch (FormatException)
            {
                // Fall back to the default state palette.
            }
        }
        return stateIndex >= 0 && stateIndex < ClassColors.Length
            ? ClassColors[stateIndex]
            : Color.FromRgb(148, 163, 184);
    }

    public static Color MapBipolar(double valueUv, double maxAbsUv)
    {
        if (!double.IsFinite(valueUv) || !double.IsFinite(maxAbsUv) || maxAbsUv <= 1e-12)
            return Color.FromRgb(247, 247, 247);

        var t = Math.Clamp((valueUv + maxAbsUv) / (2.0 * maxAbsUv), 0.0, 1.0);
        for (var i = 0; i < RdBuStops.Length - 1; i++)
        {
            var (s0, c0) = RdBuStops[i];
            var (s1, c1) = RdBuStops[i + 1];
            if (t <= s1)
            {
                var ratio = Math.Clamp((t - s0) / Math.Max(1e-9, s1 - s0), 0.0, 1.0);
                return Color.FromRgb(
                    (byte)Math.Round(c0.R + (c1.R - c0.R) * ratio),
                    (byte)Math.Round(c0.G + (c1.G - c0.G) * ratio),
                    (byte)Math.Round(c0.B + (c1.B - c0.B) * ratio));
            }
        }
        var last = RdBuStops[^1].Color;
        return Color.FromRgb(last.R, last.G, last.B);
    }
}

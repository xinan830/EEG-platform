using System.Globalization;
using System.Windows;
using System.Windows.Data;
using System.Windows.Media;

namespace BrainPlatform.Desktop.Modules.Review.Views;

/// <summary>Formats elapsed seconds as HH:mm:ss for compact displays.</summary>
public sealed class SpikeNet2TimeConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value is double s ? TimeSpan.FromSeconds(Math.Max(0, s)).ToString(@"hh\:mm\:ss") : "—";

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

/// <summary>Formats elapsed seconds as HH:mm:ss.ff for candidate rows.</summary>
public sealed class SpikeNet2TimeMsConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value is double s ? TimeSpan.FromSeconds(Math.Max(0, s)).ToString(@"hh\:mm\:ss\.ff") : "—";

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

/// <summary>Formats candidate duration (end - start) as "1.25 s".</summary>
public sealed class SpikeNet2DurationConverter : IMultiValueConverter
{
    public object Convert(object[] values, Type targetType, object parameter, CultureInfo culture) =>
        values is [double start, double end] && end >= start ? $"{end - start:F2} s" : "—";

    public object[] ConvertBack(object value, Type[] targetTypes, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

/// <summary>Translates review status enum strings to concise Chinese labels.</summary>
public sealed class SpikeNet2StatusTextConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value?.ToString() switch
        {
            "confirmed" => "已确认",
            "excluded" => "已排除",
            _ => "待复核",
        };

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

/// <summary>Maps review status enum strings to restrained semantic foreground brushes.</summary>
public sealed class SpikeNet2StatusBrushConverter : IValueConverter
{
    private static readonly Brush Confirmed = Freeze(new SolidColorBrush(Color.FromRgb(0x15, 0x80, 0x3D)));
    private static readonly Brush Excluded = Freeze(new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)));
    private static readonly Brush Pending = Freeze(new SolidColorBrush(Color.FromRgb(0xB4, 0x53, 0x09)));

    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value?.ToString() switch
        {
            "confirmed" => Confirmed,
            "excluded" => Excluded,
            _ => Pending,
        };

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();

    private static Brush Freeze(Brush b) { b.Freeze(); return b; }
}

/// <summary>Maps review status enum strings to pastel pill background brushes.</summary>
public sealed class SpikeNet2StatusBadgeBgConverter : IValueConverter
{
    private static readonly Brush Confirmed = Freeze(new SolidColorBrush(Color.FromRgb(0xDC, 0xFC, 0xE7)));
    private static readonly Brush Excluded = Freeze(new SolidColorBrush(Color.FromRgb(0xF1, 0xF5, 0xF9)));
    private static readonly Brush Pending = Freeze(new SolidColorBrush(Color.FromRgb(0xFE, 0xF3, 0xC7)));

    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value?.ToString() switch
        {
            "confirmed" => Confirmed,
            "excluded" => Excluded,
            _ => Pending,
        };

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();

    private static Brush Freeze(Brush b) { b.Freeze(); return b; }
}

/// <summary>Maps review status enum strings to pill foreground brushes.</summary>
public sealed class SpikeNet2StatusBadgeFgConverter : IValueConverter
{
    private static readonly Brush Confirmed = Freeze(new SolidColorBrush(Color.FromRgb(0x15, 0x80, 0x3D)));
    private static readonly Brush Excluded = Freeze(new SolidColorBrush(Color.FromRgb(0x64, 0x74, 0x8B)));
    private static readonly Brush Pending = Freeze(new SolidColorBrush(Color.FromRgb(0xB4, 0x53, 0x09)));

    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        value?.ToString() switch
        {
            "confirmed" => Confirmed,
            "excluded" => Excluded,
            _ => Pending,
        };

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();

    private static Brush Freeze(Brush b) { b.Freeze(); return b; }
}

/// <summary>Shows an element only when the bound status string matches ConverterParameter.</summary>
public sealed class SpikeNet2StatusEqualsToVisibilityConverter : IValueConverter
{
    public object Convert(object value, Type targetType, object parameter, CultureInfo culture) =>
        string.Equals(value?.ToString(), parameter?.ToString(), StringComparison.OrdinalIgnoreCase)
            ? Visibility.Visible
            : Visibility.Collapsed;

    public object ConvertBack(object value, Type targetType, object parameter, CultureInfo culture) =>
        throw new NotSupportedException();
}

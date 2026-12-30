using System.ComponentModel;
using System.Globalization;
using System.Windows;

namespace BrainPlatform.Desktop.Shared.Time;

/// <summary>Formats one recording's coordinates using the shared display preference.</summary>
public sealed class RecordingTimeDisplayContext : ObservableObject
{
    private readonly RecordingTimeDisplaySettings settings;
    private DateTimeOffset? recordingStartUtc;

    public RecordingTimeDisplayContext(RecordingTimeDisplaySettings settings, DateTimeOffset? startUtc = null)
    {
        this.settings = settings ?? throw new ArgumentNullException(nameof(settings));
        recordingStartUtc = startUtc == default(DateTimeOffset) ? null : startUtc;
        PropertyChangedEventManager.AddHandler(settings, OnSettingsChanged, nameof(settings.Mode));
    }

    public DateTimeOffset? RecordingStartUtc
    {
        get => recordingStartUtc;
        set
        {
            if (SetProperty(ref recordingStartUtc, value == default(DateTimeOffset) ? null : value))
                NotifyDisplayChanged();
        }
    }

    public bool CanShowClock => RecordingStartUtc is not null;
    public RecordingTimeDisplayMode EffectiveMode =>
        settings.Mode == RecordingTimeDisplayMode.Clock && !CanShowClock ? RecordingTimeDisplayMode.Relative : settings.Mode;
    public bool IsRecordTime
    {
        get => EffectiveMode == RecordingTimeDisplayMode.Relative;
        set { if (value) settings.Mode = RecordingTimeDisplayMode.Relative; }
    }
    public bool IsMinutesSeconds
    {
        get => EffectiveMode == RecordingTimeDisplayMode.MinutesSeconds;
        set { if (value) settings.Mode = RecordingTimeDisplayMode.MinutesSeconds; }
    }
    public bool IsClockTime
    {
        get => EffectiveMode == RecordingTimeDisplayMode.Clock;
        set { if (value && CanShowClock) settings.Mode = RecordingTimeDisplayMode.Clock; }
    }
    public string AxisTitle => EffectiveMode switch
    {
        RecordingTimeDisplayMode.Clock => "采集时间",
        RecordingTimeDisplayMode.MinutesSeconds => "记录时间（分:秒）",
        _ => "记录时间（s）",
    };
    public string ClockAvailabilityText => CanShowClock
        ? "采集时间由记录起点与样本时间换算，不代表外部时钟同步。"
        : "记录缺少可靠的采集起点，只能显示记录时间。";

    public string FormatPoint(double seconds) => !double.IsFinite(seconds) ? "--"
        : IsClockTime ? FormatClock(seconds, "HH:mm:ss.fff")
        : IsMinutesSeconds ? FormatMinutesSeconds(seconds, includeFractional: false)
        : FormatRelative(seconds);

    public string FormatAxis(double seconds) => !double.IsFinite(seconds) ? string.Empty
        : IsClockTime ? FormatClock(seconds, "HH:mm:ss.fff")
        : IsMinutesSeconds ? FormatMinutesSeconds(seconds, includeFractional: true)
        : seconds.ToString("0.###", CultureInfo.InvariantCulture);

    public string FormatRange(double startSeconds, double endSeconds) => !double.IsFinite(startSeconds) || !double.IsFinite(endSeconds)
        ? "--"
        : IsClockTime ? $"{FormatPoint(startSeconds)} – {FormatPoint(endSeconds)}"
        : IsMinutesSeconds ? $"{FormatMinutesSeconds(startSeconds, includeFractional: true)} – {FormatMinutesSeconds(endSeconds, includeFractional: true)}"
        : $"{startSeconds.ToString("0.###", CultureInfo.InvariantCulture)}–{FormatRelative(endSeconds)}";

    public string FormatCursor(double seconds)
    {
        if (!double.IsFinite(seconds)) return "--";
        var primary = IsMinutesSeconds ? FormatMinutesSeconds(seconds, includeFractional: false) : FormatRelative(seconds);
        if (!CanShowClock) return primary;
        var clock = FormatClock(seconds, "HH:mm:ss.fff");
        return IsClockTime ? $"{clock}（{FormatRelative(seconds)}）" : $"{primary}（{clock}）";
    }

    public static string FormatMinutesSeconds(double seconds, bool includeFractional = false)
    {
        if (!double.IsFinite(seconds)) return "--";
        var sign = seconds < 0 ? "-" : string.Empty;
        var totalMs = (long)Math.Round(Math.Abs(seconds) * 1000.0, MidpointRounding.AwayFromZero);
        var totalSeconds = totalMs / 1000L;
        var ms = (int)(totalMs % 1000L);
        var hours = totalSeconds / 3600L;
        var minutes = (totalSeconds % 3600L) / 60L;
        var secs = totalSeconds % 60L;
        var text = hours > 0
            ? $"{sign}{hours:00}:{minutes:00}:{secs:00}"
            : $"{sign}{minutes:00}:{secs:00}";
        if (includeFractional && ms > 0)
            text += "." + ms.ToString("000", CultureInfo.InvariantCulture).TrimEnd('0');
        return text;
    }

    private string FormatClock(double seconds, string format)
    {
        var start = RecordingStartUtc!.Value;
        var local = RecordingTimeMapper.ToLocalTime(start, seconds);
        if (local.Date != start.ToLocalTime().Date) format = "yyyy-MM-dd " + format;
        return local.ToString(format, CultureInfo.InvariantCulture);
    }

    private static string FormatRelative(double seconds) =>
        seconds.ToString("0.###", CultureInfo.InvariantCulture) + " s";

    private void OnSettingsChanged(object? sender, PropertyChangedEventArgs args) => NotifyDisplayChanged();

    private void NotifyDisplayChanged()
    {
        RaisePropertyChanged(nameof(EffectiveMode));
        RaisePropertyChanged(nameof(IsRecordTime));
        RaisePropertyChanged(nameof(IsMinutesSeconds));
        RaisePropertyChanged(nameof(IsClockTime));
        RaisePropertyChanged(nameof(CanShowClock));
        RaisePropertyChanged(nameof(ClockAvailabilityText));
        RaisePropertyChanged(nameof(AxisTitle));
    }
}

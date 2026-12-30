namespace BrainPlatform.Desktop.Modules.Events.Domain;

/// <summary>Compact set of built-in EEG system event presets seeded idempotently on first load.</summary>
public static class SystemEventDefinitionCatalog
{
    private static readonly DateTimeOffset SeedTimestampUtc = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    public static IReadOnlyList<EventDefinition> CreateDefaults() =>
    [
        Interval("sys-event-eyes-closed", "EYES_CLOSED", "闭眼", "静息闭眼基线与 Alpha 节律观察", "#2563EB", "闭眼开始", "闭眼结束"),
        Interval("sys-event-eyes-open", "EYES_OPEN", "睁眼", "静息睁眼基线与 Alpha 抑制对照", "#0EA5E9", "睁眼开始", "睁眼结束"),
        Interval("sys-event-hv", "HV", "过度换气", "临床深快呼吸诱发试验", "#7C3AED", "过度换气开始", "过度换气结束"),
        Interval("sys-event-ips", "IPS", "闪光刺激", "间断光刺激诱发试验", "#9333EA", "闪光刺激开始", "闪光刺激结束"),
        Interval("sys-event-bad-artifact", "BAD_ARTIFACT", "坏段 / 伪迹", "体动、肌电或电极接触不良等不可用数据段", "#EA580C", "坏段开始", "坏段结束"),
        Point("sys-event-ied-spike", "IED_SPIKE", "棘波 / 尖波", "发作间期癫痫样放电标记", "#DC2626"),
        Interval("sys-event-seizure", "SEIZURE", "临床 / 电发作", "疑似或确认的癫痫发作起止", "#991B1B", "发作开始", "发作结束"),
        Point("sys-event-note", "NOTE", "通用备注", "采集或回放过程中的临时关键记录点", "#475569"),
    ];

    private static EventDefinition Point(string id, string code, string name, string description, string color) =>
        new(id, code, name, description, color, IsEnabled: true, Shortcut: null, ShortcutScope.Global,
            EventDefinitionSource.System, Version: 1, SeedTimestampUtc, SeedTimestampUtc, EventKind.Point);

    private static EventDefinition Interval(string id, string code, string name, string description, string color, string startLabel, string endLabel) =>
        new(id, code, name, description, color, IsEnabled: true, Shortcut: null, ShortcutScope.Global,
            EventDefinitionSource.System, Version: 1, SeedTimestampUtc, SeedTimestampUtc, EventKind.Interval, startLabel, endLabel);
}

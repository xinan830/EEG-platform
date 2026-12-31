using System.Windows.Media;

namespace BrainPlatform.Desktop.Shared.Controls.Toolbar;

/// <summary>
/// Unified minimalist 24x24 single-stroke vector icon registry (Lucide-style).
/// All circles use two 180-degree arcs so WPF renders crisp closed outlines.
/// </summary>
public static class SessionToolIcons
{
    private static readonly Dictionary<string, Geometry> Registry = new(StringComparer.Ordinal)
    {
        // File & chrome
        ["back"] = Parse("M 15,6 L 9,12 L 15,18 M 9,12 H 20"),
        ["data_info"] = Parse("M 12,4 A 8,8 0 1 0 12,20 A 8,8 0 1 0 12,4 M 12,11 V 16 M 12,8.2 V 8.3"),
        ["export"] = Parse("M 12,4 V 14 M 8,10 L 12,14 L 16,10 M 5,15 V 18 A 1.5,1.5 0 0 0 6.5,19.5 H 17.5 A 1.5,1.5 0 0 0 19,18 V 15"),
        ["customize"] = Parse("M 12,8.8 A 3.2,3.2 0 1 0 12,15.2 A 3.2,3.2 0 1 0 12,8.8 M 12,4 V 6.2 M 12,17.8 V 20 M 4,12 H 6.2 M 17.8,12 H 20 M 6.4,6.4 L 8,8 M 16,16 L 17.6,17.6 M 17.6,6.4 L 16,8 M 8,16 L 6.4,17.6"),
        ["search"] = Parse("M 10.5,4 A 6.5,6.5 0 1 0 10.5,17 A 6.5,6.5 0 1 0 10.5,4 M 15.2,15.2 L 20,20"),

        // Acquisition
        ["impedance"] = Parse("M 13,3.5 L 6,13 H 12 L 11,20.5 L 18,11 H 12 Z"),
        ["start"] = Parse("M 8,5.5 L 18.5,12 L 8,18.5 Z"),
        ["pause"] = Parse("M 8.5,5.5 V 18.5 M 15.5,5.5 V 18.5"),
        ["stop"] = Parse("M 6.5,6.5 H 17.5 V 17.5 H 6.5 Z"),

        // View & annotation
        ["annotation"] = Parse("M 12,20 H 20 M 16.5,4.5 A 2.1,2.1 0 0 1 19.5,7.5 L 8.5,18.5 L 4.5,19.5 L 5.5,15.5 Z"),
        ["point_line"] = Parse("M 3,15 L 7.5,9.5 L 13,14 L 17.5,8 L 21,11.5 M 7.5,7.7 A 1.8,1.8 0 1 0 7.5,11.3 A 1.8,1.8 0 1 0 7.5,7.7 M 17.5,6.2 A 1.8,1.8 0 1 0 17.5,9.8 A 1.8,1.8 0 1 0 17.5,6.2"),
        ["waveform_overview"] = Parse("M 3.5,6.5 A 1.5,1.5 0 0 1 5,5 H 19 A 1.5,1.5 0 0 1 20.5,6.5 V 17.5 A 1.5,1.5 0 0 1 19,19 H 5 A 1.5,1.5 0 0 1 3.5,17.5 Z M 5.5,12 H 8 L 9.8,8.2 L 12.2,15.8 L 14.2,10.2 L 15.8,12 H 18.5"),
        ["events"] = Parse("M 4.5,7 H 4.6 M 9,7 H 19.5 M 4.5,12 H 4.6 M 9,12 H 19.5 M 4.5,17 H 4.6 M 9,17 H 19.5"),

        // Preprocessing
        ["preprocessing"] = Parse("M 4,7 H 8.5 M 12.5,7 H 20 M 10.5,5.2 A 1.8,1.8 0 1 0 10.5,8.8 A 1.8,1.8 0 1 0 10.5,5.2 M 4,12 H 13.5 M 17.5,12 H 20 M 15.5,10.2 A 1.8,1.8 0 1 0 15.5,13.8 A 1.8,1.8 0 1 0 15.5,10.2 M 4,17 H 6.5 M 10.5,17 H 20 M 8.5,15.2 A 1.8,1.8 0 1 0 8.5,18.8 A 1.8,1.8 0 1 0 8.5,15.2"),

        // Spectral
        ["rbp"] = Parse("M 4,19 H 20 M 7,19 V 13 M 12,19 V 7 M 17,19 V 10.5"),
        ["psd"] = Parse("M 4,19 H 20 M 4,16 C 7,16 8,6 11,6 C 14,6 14.5,14.5 20,15.5"),
        ["spectral_values"] = Parse("M 4,6 H 20 V 18 H 4 Z M 4,10.5 H 20 M 9.5,10.5 V 18 M 15,10.5 V 18"),
        ["custom_freq"] = Parse("M 4,18 H 20 M 8,5 V 18 M 16,5 V 18 M 8,10.5 H 16 M 10.5,8.5 L 8,10.5 L 10.5,12.5 M 13.5,8.5 L 16,10.5 L 13.5,12.5"),
        ["stft"] = Parse("M 5,5 H 19 V 19 H 5 Z M 5,10 H 19 M 5,14.5 H 19 M 10,5 V 19 M 14.5,5 V 19"),
        ["specparam"] = Parse("M 4,6 C 7,13 12,16.5 20,18 M 9,12 C 11,6.5 13,6.5 15,14"),

        // Nonlinear
        ["entropy"] = Parse("M 4,12 Q 8,4 12,12 T 20,12 M 4,16.5 Q 8,12 12,16.5 T 20,16.5"),
        ["pac"] = Parse("M 3,12 Q 6,5 9,12 T 15,12 T 21,12 M 3,17 C 6,17 8,14 12,17 C 16,20 18,17 21,17"),

        // Brain indices
        ["faa"] = Parse("M 12,4 V 20 M 5,14 V 10 M 8.5,16 V 8 M 15.5,13 V 11 M 19,15 V 9"),
        ["iapf"] = Parse("M 4,18 H 20 M 4,16.5 C 8,16.5 9.5,6.5 12,6.5 C 14.5,6.5 16,16.5 20,16.5 M 12,4.5 V 18"),
        ["theta_beta"] = Parse("M 4,17 Q 8,17 10,12 T 16,7 T 20,7 M 4,19 H 20"),
        ["cortical_hai"] = Parse("M 4,18 L 19,6 M 4,18 H 20 M 14,13.5 L 18,10.5"),
        ["brainbeat"] = Parse("M 3,12 H 7 L 9.5,6 L 13,18 L 15.5,10 L 17.5,12 H 21"),
        ["brainbeat_ind"] = Parse("M 3,12 H 6.5 L 9,6.5 L 12,17.5 L 14.5,9.5 L 16.5,12 H 21 M 17.5,5.5 V 8.5 M 16,7 H 19"),
        ["meditation"] = Parse("M 12,4 A 8,8 0 1 0 12,20 A 8,8 0 1 0 12,4 M 12,8.5 A 3.5,3.5 0 1 0 12,15.5 A 3.5,3.5 0 1 0 12,8.5"),
        ["fatigue"] = Parse("M 4,16 A 8,8 0 0 1 20,16 M 12,16 L 16.2,10.8 M 11,16 A 1,1 0 1 0 13,16 A 1,1 0 1 0 11,16"),

        // Brain network & dynamics
        ["connectivity"] = Parse("M 6,5 A 2,2 0 1 0 6,9 A 2,2 0 1 0 6,5 M 18,5 A 2,2 0 1 0 18,9 A 2,2 0 1 0 18,5 M 12,15 A 2,2 0 1 0 12,19 A 2,2 0 1 0 12,15 M 8,7 H 16 M 7.1,8.7 L 10.9,15.3 M 16.9,8.7 L 13.1,15.3"),
        ["dynamic_connectivity"] = Parse("M 4,8 H 9 M 15,8 H 20 M 4,16 H 13 M 17,16 H 20 M 10.5,6.2 A 1.8,1.8 0 1 0 10.5,9.8 A 1.8,1.8 0 1 0 10.5,6.2 M 15,14.2 A 1.8,1.8 0 1 0 15,17.8 A 1.8,1.8 0 1 0 15,14.2"),
        ["envelope_cap"] = Parse("M 3,12 Q 7.5,5 12,12 T 21,12 M 3,12 Q 7.5,19 12,12 T 21,12"),
        ["gaussian_hmm"] = Parse("M 4,12 H 7.5 L 10,8 L 14,16 L 16.5,12 H 20 M 4,16.5 H 20"),
        ["source_localization"] = Parse("M 12,3.5 A 8.5,8.5 0 1 0 12,20.5 A 8.5,8.5 0 1 0 12,3.5 M 12,8 A 4,4 0 1 0 12,16 A 4,4 0 1 0 12,8 M 12,2.5 V 6 M 12,18 V 21.5 M 2.5,12 H 6 M 18,12 H 21.5"),
        ["microstates"] = Parse("M 5,5 H 19 V 19 H 5 Z M 5,13.5 L 8.8,13.5 L 11,8 L 13.8,16 L 15.8,12.5 L 19,12.5"),

        // Sleep
        ["sleep_staging"] = Parse("M 18.5,14.2 A 7,7 0 1 1 9.8,5.5 A 5.5,5.5 0 0 0 18.5,14.2 Z"),
    };

    public static IReadOnlyCollection<string> AllKeys => Registry.Keys;

    public static Geometry? Resolve(string? iconKey) =>
        !string.IsNullOrWhiteSpace(iconKey) && Registry.TryGetValue(iconKey, out var geometry) ? geometry : null;

    public static Geometry Annotation => Registry["annotation"];
    public static Geometry Customize => Registry["customize"];
    public static Geometry Search => Registry["search"];
    public static Geometry Rbp => Registry["rbp"];
    public static Geometry Psd => Registry["psd"];
    public static Geometry Stft => Registry["stft"];
    public static Geometry Iapf => Registry["iapf"];
    public static Geometry Faa => Registry["faa"];
    public static Geometry ThetaBeta => Registry["theta_beta"];
    public static Geometry Brainbeat => Registry["brainbeat"];
    public static Geometry CorticalHai => Registry["cortical_hai"];
    public static Geometry Meditation => Registry["meditation"];
    public static Geometry BrainbeatInd => Registry["brainbeat_ind"];
    public static Geometry Fatigue => Registry["fatigue"];

    private static Geometry Parse(string data)
    {
        var geometry = Geometry.Parse(data);
        if (geometry.CanFreeze) geometry.Freeze();
        return geometry;
    }
}

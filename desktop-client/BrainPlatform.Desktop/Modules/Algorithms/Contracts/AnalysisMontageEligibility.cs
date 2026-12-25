using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Algorithms.Contracts;

/// <summary>Use the registered snapshot for preflight. The server validates actual usable columns.</summary>
internal static class AnalysisMontageEligibility
{
    private static readonly string[] Standard19 =
    [
        "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T3", "C3", "Cz",
        "C4", "T4", "T5", "P3", "Pz", "P4", "T6", "O1", "O2"
    ];

    private static string Site(string role) => role.Trim().ToUpperInvariant() switch
    {
        "T7" => "T3", "T8" => "T4", "P7" => "T5", "P8" => "T6", var site => site
    };

    internal static bool IsCorticalCandidate(HistoricalMontageOutput output)
    {
        var site = Site(output.Formula?.Positive ?? output.Role);
        return output.Available && site is not ("A1" or "A2" or "M1" or "M2" or "TP9" or "TP10" or "REF" or "GND")
            && !site.StartsWith("EOG") && !site.StartsWith("ECG") && !site.StartsWith("EMG");
    }

    internal static string Reference(HistoricalMontageDescriptor montage, MontageProfile? profile)
    {
        if (montage.Outputs.Any(o => o.Formula != null))
        {
            if (montage.Outputs.Any(o => o.Formula is not { } f || string.IsNullOrWhiteSpace(f.Positive)
                || string.IsNullOrWhiteSpace(f.NegativeKind)
                || !string.Equals(f.Positive, o.Role, StringComparison.OrdinalIgnoreCase)
                || !MatchesOutput(o.Id, f, montage.Outputs.Count))) return "UNKNOWN";
            if (montage.Outputs.Select(o => o.Role.Trim()).Distinct(StringComparer.OrdinalIgnoreCase).Count()
                != montage.Outputs.Count) return "UNKNOWN";
            return Describe(montage.Outputs.Select(o => o.Formula).ToArray());
        }
        // Older registrations may not include per-output formulas.
        if (profile != null && (profile.Id == montage.Id || profile.Id == montage.SourceProfileId)
            && profile.DerivedChannels.Count > 0)
            return Describe(profile.DerivedChannels.Select(c => new HistoricalMontageFormula(
                c.PositiveLabel, c.NegativeKind.ToString(), c.NegativeLabels)).ToArray());
        var labels = montage.Outputs.Where(o => o.Available).Select(o => o.Label).ToArray();
        if (labels.Length > 0 && labels.All(l => l.EndsWith("-AVG", StringComparison.OrdinalIgnoreCase))) return "AVG";
        if (montage.IsAcquisitionDefault || labels.Length > 0 && labels.All(l => l.EndsWith("-REF", StringComparison.OrdinalIgnoreCase)))
            return "REF";
        return montage.Label;
    }

    private static bool MatchesOutput(string id, HistoricalMontageFormula formula, int count)
    {
        if (string.IsNullOrWhiteSpace(id)) return false;
        var site = formula.Positive.Trim();
        bool Matches(string label) => string.Equals(id.Trim(), label, StringComparison.OrdinalIgnoreCase);
        return formula.NegativeKind.ToLowerInvariant() switch
        {
            "channel" => count >= 2 && formula.NegativeLabels is [string reference]
                && !string.Equals(site, reference.Trim(), StringComparison.OrdinalIgnoreCase)
                && Matches($"{site}-{reference.Trim()}"),
            "originalhardwarereference" => Matches(site) || Matches($"{site}-REF"),
            "mean" => Matches(site) || Matches($"{site}-AVG"),
            "specifiedpair" => Matches($"{site}-PAIR"),
            _ => false
        };
    }

    private static string Describe(HistoricalMontageFormula?[] formulas)
    {
        if (formulas.FirstOrDefault() is not { NegativeLabels: { } negatives } first) return "UNKNOWN";
        var pool = negatives.ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (pool.Count != negatives.Count || negatives.Any(string.IsNullOrWhiteSpace) ||
            formulas.Any(f => f?.NegativeLabels is null ||
                !string.Equals(f.NegativeKind, first.NegativeKind, StringComparison.OrdinalIgnoreCase) ||
                f.NegativeLabels.Count != pool.Count || !pool.SetEquals(f.NegativeLabels))) return "MIXED";

        return first.NegativeKind.ToLowerInvariant() switch
        {
            "originalhardwarereference" when pool.Count == 0 => "REF",
            "mean" when pool.Count >= 2 => pool.Count == 19 && pool.Select(Site).ToHashSet().SetEquals(Standard19.Select(Site))
                ? "AVG" : $"MEAN({string.Join(",", negatives)})",
            "channel" when pool.Count == 1 && formulas.All(f => !pool.Contains(f!.Positive))
                && formulas.Select(f => f!.Positive).Distinct(StringComparer.OrdinalIgnoreCase).Count() == formulas.Length
                => $"REF({negatives[0]})",
            "specifiedpair" when pool.Count == 2 => $"PAIR({string.Join(",", negatives)})",
            _ => "UNKNOWN"
        };
    }

    internal static bool IsBrainbeatPair(HistoricalMontageDescriptor? montage, string fz, string pz)
    {
        if (montage != null && montage.Outputs.Any(o => o.Formula != null))
        {
            bool Matches(string id, string site) => montage.Outputs.Any(o => o.Available &&
                string.Equals(o.Id, id, StringComparison.OrdinalIgnoreCase) &&
                string.Equals(o.Role, site, StringComparison.OrdinalIgnoreCase));
            var reference = Reference(montage, null);
            return reference is not ("UNKNOWN" or "MIXED") && !reference.StartsWith("PAIR(")
                && Matches(fz, "Fz") && Matches(pz, "Pz");
        }
        return new[] { "", "-REF", "-AVG" }.Any(suffix =>
            string.Equals(fz, "Fz" + suffix, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(pz, "Pz" + suffix, StringComparison.OrdinalIgnoreCase));
    }

    internal static int MinimumSites(string panel) => panel switch
    {
        "source_localization" => 19, "microstates" => 8, "connectivity" or "dynamic_connectivity" => 2,
        "envelope_cap" or "gaussian_hmm" => 3, _ => 0
    };

    internal static string? BlockReason(string panel, HistoricalMontageDescriptor? montage)
    {
        var minimum = MinimumSites(panel);
        if (minimum == 0 || montage == null || !montage.Outputs.Any(o => o.Formula != null)) return null;

        var reference = Reference(montage, null);
        if (reference is "UNKNOWN" or "MIXED" || panel != "microstates" && reference.StartsWith("PAIR("))
            return "当前导联不能提供可验证的共同参考，请选择硬件参考、平均参考或同一通道参考。";
        var sites = montage.Outputs.Where(IsCorticalCandidate).Select(o => Site(o.Formula!.Positive)).ToHashSet();
        if (panel != "source_localization")
            return sites.Count < minimum ? $"当前最多有 {sites.Count} 个皮层电极，此分析至少需要 {minimum} 个。请检查导联配置。" : null;
        var missing = Standard19.Where(s => !sites.Contains(Site(s))).ToArray();
        return missing.Length == 0 ? null :
            $"模板源定位需要 19 个标准皮层电极，当前 {19 - missing.Length} 个，缺少 {string.Join("、", missing)}。请选择保留完整电极的参考导联。";
    }
}

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.CorticalHai;

/// <summary>Choose explicit source labels; the backend remains the formula/reference authority.</summary>
internal static class CorticalHaiSources
{
    internal static IReadOnlyList<string> Select(IEnumerable<string> names, HistoricalMontageDescriptor? montage = null)
    {
        var sources = FindAvailable(names, montage);
        if (sources.Count == 0)
            throw new InvalidOperationException("需要 Fz、Pz 及 Oz（或 O1、O2），不能用其他电极替代。");
        return sources;
    }

    internal static IReadOnlyList<string> FindAvailable(IEnumerable<string> names, HistoricalMontageDescriptor? montage = null)
    {
        var available = names.ToArray();
        string? Find(string role) => montage?.Outputs.FirstOrDefault(output => output.Available &&
            string.Equals(output.Role, role, StringComparison.OrdinalIgnoreCase))?.Id
            ?? available.FirstOrDefault(name => new[] { role, role + "-REF", role + "-AVG" }
                .Contains(name, StringComparer.OrdinalIgnoreCase));
        var fz = Find("Fz");
        var pz = Find("Pz");
        var oz = Find("Oz");
        var o1 = Find("O1");
        var o2 = Find("O2");
        if (fz is null || pz is null || (oz is null && (o1 is null || o2 is null)))
            return [];
        return oz is not null ? [fz, pz, oz] : [fz, pz, o1!, o2!];
    }
}

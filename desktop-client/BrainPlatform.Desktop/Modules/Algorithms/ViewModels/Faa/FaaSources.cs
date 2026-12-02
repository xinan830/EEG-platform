using BrainPlatform.Desktop.Modules.Algorithms.Contracts;

namespace BrainPlatform.Desktop.Modules.Algorithms.ViewModels.Faa;

/// <summary>UI source hints only; backend validates the actual formulas and shared reference.</summary>
internal static class FaaSources
{
    internal static (string Left, string Right) Select(IEnumerable<string> channels, HistoricalMontageDescriptor? montage)
    {
        var names = channels.ToArray();
        string Find(string role) => names.FirstOrDefault(name =>
            string.Equals(montage?.Outputs.FirstOrDefault(output => output.Available &&
                string.Equals(output.Id, name, StringComparison.OrdinalIgnoreCase))?.Role ??
                name.Replace("-REF", "", StringComparison.OrdinalIgnoreCase).Replace("-AVG", "", StringComparison.OrdinalIgnoreCase),
                role, StringComparison.OrdinalIgnoreCase)) ?? throw new InvalidOperationException($"FAA 缺少 {role} 来源通道。");
        return (Find("F3"), Find("F4"));
    }
}

using BrainPlatform.Desktop.Modules.Channels.Api;
using BrainPlatform.Desktop.Modules.Channels.Domain;
using BrainPlatform.Desktop.Modules.Channels.Views;
using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Montages.Views;

public sealed record MontageDirectionArrow(string FromLabel, string ToLabel, double FromX, double FromY, double ToX, double ToY);
public sealed record MontageDirectionPoint(string Label, double X, double Y);

/// <summary>Projects display-montage equations onto configured electrode map locations.</summary>
public static class MontageDirectionProjection
{
    public static IReadOnlyList<MontageDirectionArrow> CreateArrows(
        IReadOnlyDictionary<string, ElectrodeMapPosition> positions,
        IEnumerable<DerivedMontageChannel> rows)
    {
        var arrows = new List<MontageDirectionArrow>();
        foreach (var row in rows)
        {
            if (!positions.TryGetValue(row.PositiveLabel, out var positive)) continue;
            IEnumerable<string> targets = row.NegativeKind switch
            {
                MontageNegativeKind.OriginalHardwareReference => ["REF"],
                MontageNegativeKind.Channel or MontageNegativeKind.Mean or MontageNegativeKind.SpecifiedPair => row.NegativeLabels,
                _ => [],
            };
            foreach (var target in targets.Distinct(StringComparer.OrdinalIgnoreCase))
            {
                if (!positions.TryGetValue(target, out var negative) || string.Equals(target, row.PositiveLabel, StringComparison.OrdinalIgnoreCase)) continue;
                arrows.Add(new MontageDirectionArrow(row.PositiveLabel, target,
                    positive.X, positive.Y, negative.X, negative.Y));
            }
        }
        return arrows;
    }

    public static Dictionary<string, ElectrodeMapPosition> ConfiguredPositions(ChannelConfigurationProfile configuration)
    {
        var positions = new Dictionary<string, ElectrodeMapPosition>(StringComparer.OrdinalIgnoreCase)
        {
            ["REF"] = configuration.ReferenceMapPosition ?? ElectrodeMapDefaults.Reference,
            ["GND"] = configuration.GroundMapPosition ?? ElectrodeMapDefaults.Ground,
        };
        foreach (var channel in configuration.Channels)
        {
            var label = channel.ElectrodeLabel.Trim();
            if (label.Length == 0) continue;
            var position = channel.ManualMapPosition ?? ElectrodeMapProjection.ResolvePosition(label, channel.ElectrodeLocation);
            if (position is not null) positions.TryAdd(label, position);
        }
        return positions;
    }

    public static async Task<IReadOnlyDictionary<string, ElectrodeMapPosition>> ResolveStandardPositionsAsync(
        IElectrodeLocationClient client, IReadOnlyList<string> labels, CancellationToken cancellationToken)
    {
        const int maxLabelsPerRequest = 128;
        var positions = new Dictionary<string, ElectrodeMapPosition>(StringComparer.OrdinalIgnoreCase);
        foreach (var batch in labels.Chunk(maxLabelsPerRequest))
            await AddStandardPositionsAsync(client, batch, positions, cancellationToken);
        return positions;
    }

    private static async Task AddStandardPositionsAsync(IElectrodeLocationClient client, IReadOnlyList<string> labels,
        Dictionary<string, ElectrodeMapPosition> positions, CancellationToken cancellationToken)
    {
        var results = await client.ResolveAsync(labels, cancellationToken);
        if (results.Count != labels.Count)
            throw new InvalidOperationException("标准位置解析响应数量与请求通道数不一致。");

        for (var index = 0; index < results.Count; index++)
        {
            var result = results[index];
            var label = labels[index];
            if (!string.Equals(result.RequestedLabel, label, StringComparison.Ordinal) ||
                result.Status is not ("available" or "unavailable"))
                throw new InvalidOperationException("标准位置解析响应的通道顺序或状态无效。");
            if (result.Status == "unavailable") continue;

            if (result.CanonicalSite is not { } site || result.Coordinates is not { Length: 3 } xyz ||
                result.MapCoordinates is not { Length: 2 } map)
                throw new InvalidOperationException("标准电极坐标响应不完整。");

            var snapshot = new ElectrodeLocationSnapshot(site, xyz[0], xyz[1], xyz[2],
                result.CoordinateFrame ?? "", result.CoordinateUnit ?? "", result.SourceId, result.SourceVersion, map[0], map[1]);
            positions.Add(label, ElectrodeMapProjection.ResolvePosition(label, snapshot) ??
                throw new InvalidOperationException("标准电极坐标响应无效。"));
        }
    }
}

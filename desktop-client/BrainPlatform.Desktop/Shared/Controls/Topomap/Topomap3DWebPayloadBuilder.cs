using System.Globalization;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Api;

namespace BrainPlatform.Desktop.Shared.Controls.Topomap;

internal static class Topomap3DWebPayloadBuilder
{
    internal static readonly JsonSerializerOptions CamelJsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
    };

    internal static string BuildSceneStateJson(
        ElectrodeScalpModel3D scalp,
        IReadOnlyList<string> labels,
        TopomapField? field,
        TopomapColorScaleState? scaleState,
        bool isPreview,
        bool showDim,
        string? windowText,
        bool enableLabModes = false,
        bool hideInternalModeTabs = false,
        string? forcedMode = null,
        IReadOnlyList<ElectrodeLocation3D>? customLocations = null,
        bool showLabels = true)
    {
        var electrodes = new List<object>();
        object scaleInfo;
        var isRealField = field is not null;

        if (isRealField)
        {
            var rawValues = new Dictionary<string, (double Value, string DisplayLabel)>(StringComparer.OrdinalIgnoreCase);
            foreach (var point in field!.Points)
            {
                if (point.Value is not { } val || !double.IsFinite(val)) continue;
                if (!string.IsNullOrWhiteSpace(point.Status) &&
                    !string.Equals(point.Status, "included", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(point.Status, "ok", StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(point.Status, "valid", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                foreach (var candidate in Topomap3DScenePreparer.CandidateSiteNames(point))
                {
                    rawValues.TryAdd(candidate, (val, candidate));
                }
            }

            var matched = new List<(ElectrodeLocation3D Site, string DisplayLabel, double Value)>();
            foreach (var group in scalp.ElectrodeLocations
                         .Where(site => rawValues.ContainsKey(site.Channel) || rawValues.ContainsKey(site.CanonicalChannel))
                         .GroupBy(site => site.CanonicalChannel, StringComparer.OrdinalIgnoreCase))
            {
                var site = group.First();
                var (val, displayLabel) = rawValues.TryGetValue(site.Channel, out var direct)
                    ? direct
                    : rawValues[site.CanonicalChannel];
                matched.Add((site, displayLabel, val));
            }

            var (scaleMin, scaleMax) = Topomap3DScenePreparer.ResolveFieldScaleBounds(
                field, matched.Select(item => item.Value).ToArray(), scaleState);
            var span = scaleMax - scaleMin;
            foreach (var (site, displayLabel, val) in matched)
            {
                var norm = span > 1e-12 ? Math.Clamp((val - scaleMin) / span, 0d, 1d) : 0.5;
                electrodes.Add(new
                {
                    label = displayLabel,
                    canonical = site.CanonicalChannel,
                    x = site.CoordinateGnm[0],
                    y = site.CoordinateGnm[1],
                    z = site.CoordinateGnm[2],
                    valueNorm = norm,
                    value = val,
                });
            }

            var mid = (scaleMin + scaleMax) * 0.5;
            scaleInfo = new
            {
                unit = FormatUnitLabel(field.Unit),
                rawUnit = field.Unit,
                minText = FormatScaleTick(scaleMin, field.Unit),
                midText = FormatScaleTick(mid, field.Unit),
                maxText = FormatScaleTick(scaleMax, field.Unit),
            };
        }
        else if (customLocations is { Count: > 0 })
        {
            foreach (var site in customLocations)
            {
                if (site.CoordinateGnm.Count < 3) continue;
                electrodes.Add(new
                {
                    label = site.Channel,
                    canonical = site.CanonicalChannel,
                    x = site.CoordinateGnm[0],
                    y = site.CoordinateGnm[1],
                    z = site.CoordinateGnm[2],
                });
            }

            scaleInfo = new
            {
                unit = "示意强度",
                minText = "0.0 低",
                midText = "0.5 中",
                maxText = "1.0 高",
            };
        }
        else
        {
            var normalizedToOriginal = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            foreach (var raw in labels)
            {
                if (string.IsNullOrWhiteSpace(raw)) continue;
                var trimmed = raw.Trim();
                normalizedToOriginal.TryAdd(trimmed, trimmed);
                var canonical = CanonicalSiteKey(trimmed);
                normalizedToOriginal.TryAdd(canonical, trimmed);
            }

            foreach (var group in scalp.ElectrodeLocations
                         .Where(site => normalizedToOriginal.ContainsKey(site.Channel) || normalizedToOriginal.ContainsKey(site.CanonicalChannel))
                         .GroupBy(site => site.CanonicalChannel, StringComparer.OrdinalIgnoreCase))
            {
                var site = group.First();
                var displayLabel = normalizedToOriginal.TryGetValue(site.Channel, out var direct)
                    ? direct
                    : normalizedToOriginal.TryGetValue(site.CanonicalChannel, out var byCanon)
                        ? byCanon
                        : site.Channel;
                electrodes.Add(new
                {
                    label = displayLabel,
                    canonical = site.CanonicalChannel,
                    x = site.CoordinateGnm[0],
                    y = site.CoordinateGnm[1],
                    z = site.CoordinateGnm[2],
                });
            }

            scaleInfo = new
            {
                unit = "示意强度",
                minText = "0.0 低",
                midText = "0.5 中",
                maxText = "1.0 高",
            };
        }

        return JsonSerializer.Serialize(new
        {
            type = "setSceneState",
            isRealField,
            isPreviewHeatmap = isPreview,
            enableLabModes,
            hideInternalModeTabs,
            forcedMode = string.IsNullOrWhiteSpace(forcedMode) ? null : forcedMode.Trim(),
            showDimSwitcher = showDim,
            windowText = string.IsNullOrWhiteSpace(windowText) ? null : windowText.Trim(),
            scaleInfo,
            showLabels,
            electrodes,
        }, CamelJsonOptions);
    }

    private static string CanonicalSiteKey(string raw)
    {
        var key = raw.Trim().ToUpperInvariant();
        if (key.StartsWith("EEG ", StringComparison.Ordinal)) key = key[4..].Trim();
        foreach (var suffix in new[] { "-REF", "-AVG", "-A1", "-A2", "-M1", "-M2" })
        {
            if (key.EndsWith(suffix, StringComparison.Ordinal))
            {
                key = key[..^suffix.Length].Trim();
                break;
            }
        }
        return key switch
        {
            "T3" => "T7",
            "T4" => "T8",
            "T5" => "P7",
            "T6" => "P8",
            _ => key,
        };
    }

    private static string FormatUnitLabel(string? unit) => unit switch
    {
        "ratio" => "相对功率 (%)",
        "uV^2" => "µV²",
        "V^2/Hz" => "V²/Hz",
        "dB" => "dB",
        null or "" => "强度",
        _ => unit,
    };

    private static string FormatScaleTick(double value, string? unit)
    {
        if (string.Equals(unit, "ratio", StringComparison.OrdinalIgnoreCase))
            return $"{value * 100d:0.#}%";
        if (Math.Abs(value) >= 100 || (Math.Abs(value) < 0.01 && value != 0))
            return value.ToString("G3", CultureInfo.InvariantCulture);
        return value.ToString("0.##", CultureInfo.InvariantCulture);
    }
}

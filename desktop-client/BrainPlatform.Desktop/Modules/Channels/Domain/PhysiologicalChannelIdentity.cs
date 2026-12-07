using System.Text.Json.Serialization;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;

namespace BrainPlatform.Desktop.Modules.Channels.Domain;

public static class PhysiologicalPrimaryTypes
{
    public const string Eeg = "eeg";
    public const string DedicatedEog = "dedicated_eog";
    public const string Ecg = "ecg";
    public const string Emg = "emg";
    public const string Unconfirmed = "unconfirmed";

    public static IReadOnlyList<string> All { get; } = new[] { Eeg, DedicatedEog, Ecg, Emg, Unconfirmed };
}

public static class PhysiologicalSites
{
    public const string LeftEye = "left_eye";
    public const string RightEye = "right_eye";
    public const string Chin = "chin";
    public const string LimbLeft = "limb_left";
    public const string LimbRight = "limb_right";

    public static IReadOnlyList<string> EogSites { get; } = new[] { LeftEye, RightEye };
    public static IReadOnlyList<string> EmgSites { get; } = new[] { Chin, LimbLeft, LimbRight };
}

public static class PhysiologicalSecondaryUses
{
    public const string EogProxy = "eog_proxy";
}

/// <summary>
/// Value-equatable physiological identity for one device-declared physiological analog input.
/// Kept separate from electrode label, acquisition kind, display selection, and electrode location.
/// </summary>
public sealed class PhysiologicalChannelIdentity : IEquatable<PhysiologicalChannelIdentity>
{
    public static PhysiologicalChannelIdentity DefaultEeg { get; } =
        new(PhysiologicalPrimaryTypes.Eeg, null, []);

    [JsonConstructor]
    public PhysiologicalChannelIdentity(
        string primaryType,
        string? site = null,
        IReadOnlyList<string>? secondaryUses = null)
    {
        PrimaryType = NormalizePrimaryType(primaryType);
        Site = string.IsNullOrWhiteSpace(site) ? null : site.Trim().ToLowerInvariant();
        SecondaryUses = secondaryUses is { Count: > 0 }
            ? secondaryUses
                .Where(item => !string.IsNullOrWhiteSpace(item))
                .Select(item => item.Trim().ToLowerInvariant())
                .Distinct(StringComparer.Ordinal)
                .OrderBy(item => item, StringComparer.Ordinal)
                .ToArray()
            : [];
    }

    public string PrimaryType { get; }

    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Site { get; }

    public IReadOnlyList<string> SecondaryUses { get; }

    [JsonIgnore]
    public bool IsDefaultEeg =>
        PrimaryType == PhysiologicalPrimaryTypes.Eeg && Site is null && SecondaryUses.Count == 0;

    [JsonIgnore]
    public bool IsEegPrimary => PrimaryType == PhysiologicalPrimaryTypes.Eeg;

    [JsonIgnore]
    public bool IsDedicatedAuxiliary =>
        PrimaryType is PhysiologicalPrimaryTypes.DedicatedEog
            or PhysiologicalPrimaryTypes.Ecg
            or PhysiologicalPrimaryTypes.Emg;

    [JsonIgnore]
    public bool IsEogProxy =>
        IsEegPrimary && SecondaryUses.Contains(PhysiologicalSecondaryUses.EogProxy, StringComparer.Ordinal);

    public static bool IsEligibleInput(AcquisitionChannelKind kind) =>
        kind is AcquisitionChannelKind.Reference or AcquisitionChannelKind.Bipolar;

    public static PhysiologicalChannelIdentity Create(
        string? primaryType,
        string? site = null,
        bool useAsEogProxy = false)
    {
        var normalizedType = NormalizePrimaryType(primaryType);
        var normalizedSite = string.IsNullOrWhiteSpace(site) ? null : site.Trim().ToLowerInvariant();
        var uses = useAsEogProxy ? new[] { PhysiologicalSecondaryUses.EogProxy } : Array.Empty<string>();
        return new PhysiologicalChannelIdentity(normalizedType, normalizedSite, uses);
    }

    public string? ValidateFor(int nativeChannelIndex, AcquisitionChannelKind kind)
    {
        if (!IsEligibleInput(kind))
        {
            return $"设备输入 {nativeChannelIndex}（{kind}）不是生理模拟输入，不能分配生理身份。";
        }
        if (!PhysiologicalPrimaryTypes.All.Contains(PrimaryType, StringComparer.Ordinal))
        {
            return $"设备输入 {nativeChannelIndex} 的主生理类型“{PrimaryType}”无效。";
        }
        if (Site is not null)
        {
            var validSites = PrimaryType switch
            {
                PhysiologicalPrimaryTypes.DedicatedEog => PhysiologicalSites.EogSites,
                PhysiologicalPrimaryTypes.Emg => PhysiologicalSites.EmgSites,
                _ => Array.Empty<string>(),
            };
            if (!validSites.Contains(Site, StringComparer.Ordinal))
            {
                return $"设备输入 {nativeChannelIndex} 的部位“{Site}”与主生理类型“{PrimaryType}”不兼容。";
            }
        }
        if (SecondaryUses.Count > 0)
        {
            if (PrimaryType != PhysiologicalPrimaryTypes.Eeg ||
                SecondaryUses.Any(use => use != PhysiologicalSecondaryUses.EogProxy))
            {
                return $"设备输入 {nativeChannelIndex} 的兼任用途与主生理类型“{PrimaryType}”不兼容。";
            }
        }
        return null;
    }

    public string FormatDisplaySummary() => (PrimaryType, Site, IsEogProxy) switch
    {
        (PhysiologicalPrimaryTypes.Eeg, _, true) => "EEG · 兼任 EOG 代理",
        (PhysiologicalPrimaryTypes.Eeg, _, false) => "EEG",
        (PhysiologicalPrimaryTypes.DedicatedEog, PhysiologicalSites.LeftEye, _) => "专用 EOG · 左眼",
        (PhysiologicalPrimaryTypes.DedicatedEog, PhysiologicalSites.RightEye, _) => "专用 EOG · 右眼",
        (PhysiologicalPrimaryTypes.DedicatedEog, _, _) => "专用 EOG",
        (PhysiologicalPrimaryTypes.Ecg, _, _) => "专用 ECG",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.Chin, _) => "专用 EMG · 下巴",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.LimbLeft, _) => "专用 EMG · 左腿",
        (PhysiologicalPrimaryTypes.Emg, PhysiologicalSites.LimbRight, _) => "专用 EMG · 右腿",
        (PhysiologicalPrimaryTypes.Emg, _, _) => "专用 EMG",
        _ => "待确认",
    };

    public bool Equals(PhysiologicalChannelIdentity? other)
    {
        if (ReferenceEquals(this, other)) return true;
        if (other is null) return false;
        return string.Equals(PrimaryType, other.PrimaryType, StringComparison.Ordinal) &&
               string.Equals(Site, other.Site, StringComparison.Ordinal) &&
               SecondaryUses.SequenceEqual(other.SecondaryUses, StringComparer.Ordinal);
    }

    public override bool Equals(object? obj) => Equals(obj as PhysiologicalChannelIdentity);

    public override int GetHashCode()
    {
        var hash = new HashCode();
        hash.Add(PrimaryType, StringComparer.Ordinal);
        hash.Add(Site, StringComparer.Ordinal);
        foreach (var use in SecondaryUses) hash.Add(use, StringComparer.Ordinal);
        return hash.ToHashCode();
    }

    private static string NormalizePrimaryType(string? raw)
    {
        var text = (raw ?? string.Empty).Trim().ToLowerInvariant();
        return text switch
        {
            "" => PhysiologicalPrimaryTypes.Eeg,
            "eog" => PhysiologicalPrimaryTypes.DedicatedEog,
            _ => text,
        };
    }
}

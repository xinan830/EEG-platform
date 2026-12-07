using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Domain;
using BrainPlatform.Desktop.Modules.Montages.Domain;

namespace BrainPlatform.Desktop.Modules.Acquisition.Analysis;

/// <summary>
/// Projects only EEG-primary channels (including EEG+EOG proxies) into live analysis sessions,
/// matching the backend offline scientific channel partition.
/// </summary>
internal static class LiveEegIdentityProjection
{
    private static readonly JsonSerializerOptions SnapshotOptions = new()
    {
        PropertyNameCaseInsensitive = true,
    };

    internal static IReadOnlyList<AcquisitionChannel> ProjectEegSourceChannels(
        AcquisitionStreamMetadata stream,
        ChannelConfigurationProfile? snapshot = null)
    {
        var profile = snapshot ?? TryReadSnapshot(stream);
        var analog = stream.Channels
            .Where(channel => channel.Kind is AcquisitionChannelKind.Reference or AcquisitionChannelKind.Bipolar);
        if (profile is null)
        {
            return analog.ToArray();
        }
        var byNative = profile.Channels.ToDictionary(entry => entry.NativeChannelIndex);
        return analog
            .Where(channel => !byNative.TryGetValue(channel.NativeChannelIndex, out var entry) ||
                              entry.EffectivePhysiologicalIdentity.IsEegPrimary)
            .ToArray();
    }

    internal static MontageProfile FilterMontageProfileForLiveEeg(MontageProfile profile)
    {
        var nonEegLabels = profile.ChannelConfigurationSnapshot.Channels
            .Where(channel => !channel.EffectivePhysiologicalIdentity.IsEegPrimary &&
                              !string.IsNullOrWhiteSpace(channel.ElectrodeLabel))
            .Select(channel => channel.ElectrodeLabel.Trim())
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (nonEegLabels.Count == 0)
        {
            return profile;
        }

        var filteredDerived = profile.DerivedChannels
            .Where(channel => !nonEegLabels.Contains(channel.PositiveLabel.Trim()) &&
                              channel.NegativeLabels.All(neg => !nonEegLabels.Contains(neg.Trim())))
            .ToArray();
        var filteredAvg = profile.AverageReferenceLabels?
            .Where(label => !nonEegLabels.Contains(label.Trim()))
            .ToArray();
        return profile with
        {
            DerivedChannels = filteredDerived,
            AverageReferenceLabels = filteredAvg,
        };
    }

    internal static IReadOnlySet<int> EegPrimaryNativeIndexes(ChannelConfigurationProfile profile) =>
        profile.Channels
            .Where(channel => channel.EffectivePhysiologicalIdentity.IsEegPrimary)
            .Select(channel => channel.NativeChannelIndex)
            .ToHashSet();

    internal static IReadOnlySet<string> EegPrimaryLabels(ChannelConfigurationProfile profile) =>
        profile.Channels
            .Where(channel => channel.EffectivePhysiologicalIdentity.IsEegPrimary &&
                              !string.IsNullOrWhiteSpace(channel.ElectrodeLabel))
            .Select(channel => channel.ElectrodeLabel.Trim())
            .ToHashSet(StringComparer.OrdinalIgnoreCase);

    internal static ChannelConfigurationProfile? TryReadSnapshot(AcquisitionStreamMetadata stream)
    {
        if (!stream.HardwareConfiguration.TryGetValue("channel_configuration_snapshot_json", out var raw) ||
            string.IsNullOrWhiteSpace(raw))
        {
            return null;
        }
        try
        {
            return JsonSerializer.Deserialize<ChannelConfigurationProfile>(raw, SnapshotOptions);
        }
        catch (JsonException)
        {
            return null;
        }
    }
}

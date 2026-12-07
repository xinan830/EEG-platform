using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Analysis;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Acquisition.Runtime;
using BrainPlatform.Desktop.Modules.Channels.Domain;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Acquisition;

public sealed class LiveEegIdentityProjectionTests
{
    [Fact]
    public void Live_projection_keeps_eeg_and_eog_proxy_while_excluding_dedicated_auxiliaries()
    {
        var profile = new ChannelConfigurationProfile(
            "cfg", "Test", "", ChannelConfigurationSource.User, "sig",
            [
                new ChannelConfigurationEntry(0, AcquisitionChannelKind.Reference, "Fp1", true, 0,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("eeg", useAsEogProxy: true)),
                new ChannelConfigurationEntry(1, AcquisitionChannelKind.Reference, "F3", true, 1),
                new ChannelConfigurationEntry(2, AcquisitionChannelKind.Bipolar, "EOG_L", true, 2,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("dedicated_eog", site: "left_eye")),
                new ChannelConfigurationEntry(3, AcquisitionChannelKind.Bipolar, "EMG_Chin", true, 3,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("emg", site: "chin")),
            ],
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);

        var stream = new AcquisitionStreamMetadata(
            "dev", "Dev", 250,
            [
                new AcquisitionChannel(0, 0, "Fp1", AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannel(1, 1, "F3", AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannel(2, 2, "EOG_L", AcquisitionChannelKind.Bipolar, "V"),
                new AcquisitionChannel(3, 3, "EMG_Chin", AcquisitionChannelKind.Bipolar, "V"),
                new AcquisitionChannel(4, 4, "Counter", AcquisitionChannelKind.SampleCounter, "count"),
            ],
            4, DateTimeOffset.UtcNow)
        {
            HardwareConfiguration = new Dictionary<string, string>
            {
                ["channel_configuration_snapshot_json"] = JsonSerializer.Serialize(profile),
            },
        };

        var projected = LiveEegIdentityProjection.ProjectEegSourceChannels(stream);
        Assert.Equal(["Fp1", "F3"], projected.Select(c => c.Label!).ToArray());
        Assert.Equal(["Fp1", "F3"], LiveSpectralPresentation.AnalysisChannelNames(stream));

        var montage = new MontageProfile(
            "m1", "M", "", MontageProfileSource.User, "sig", ChannelConfigurationFingerprint.Create(profile), profile,
            [
                new DerivedMontageChannel("Fp1-REF", "Fp1", MontageNegativeKind.OriginalHardwareReference, [], 0),
                new DerivedMontageChannel("F3-REF", "F3", MontageNegativeKind.OriginalHardwareReference, [], 1),
                new DerivedMontageChannel("EOG_L-REF", "EOG_L", MontageNegativeKind.OriginalHardwareReference, [], 2),
            ],
            1, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        var coordinator = new LiveMontageCoordinator(montage);
        Assert.Equal(["Fp1-REF", "F3-REF"], coordinator.Current.OrderedChannelNames);

        var filtered = LiveEegIdentityProjection.FilterMontageProfileForLiveEeg(montage);
        Assert.Equal(["Fp1-REF", "F3-REF"], filtered.DerivedChannels.Select(c => c.Name).ToArray());
    }
}

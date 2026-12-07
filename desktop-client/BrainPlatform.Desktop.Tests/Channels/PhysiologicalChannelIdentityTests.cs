using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Channels.Domain;
using BrainPlatform.Desktop.Modules.Channels.Validation;
using BrainPlatform.Desktop.Modules.Channels.ViewModels;
using BrainPlatform.Desktop.Modules.Channels.Views;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Montages.Validation;
using BrainPlatform.Desktop.Modules.Montages.ViewModels;
using BrainPlatform.Desktop.Modules.Projects.Api;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Channels;

public sealed class PhysiologicalChannelIdentityTests
{
    [Fact]
    public void Legacy_profile_defaults_to_eeg_with_byte_identical_fingerprint_and_explicit_identity_changes_digest()
    {
        var legacyJson = """
        {
          "Id": "p1",
          "Name": "Legacy",
          "Description": "",
          "Source": 1,
          "DeviceSignature": "sig-1",
          "Channels": [
            { "NativeChannelIndex": 0, "ExpectedKind": 1, "ElectrodeLabel": "Fp1", "IsSelectedForDisplay": true, "DisplayOrder": 0 },
            { "NativeChannelIndex": 1, "ExpectedKind": 1, "ElectrodeLabel": "F3", "IsSelectedForDisplay": true, "DisplayOrder": 1 }
          ],
          "CreatedAtUtc": "2026-01-01T00:00:00Z",
          "UpdatedAtUtc": "2026-01-01T00:00:00Z"
        }
        """;
        var loaded = JsonSerializer.Deserialize<ChannelConfigurationProfile>(legacyJson)!;
        Assert.True(loaded.Channels[0].EffectivePhysiologicalIdentity.IsDefaultEeg);
        Assert.Equal("eeg", loaded.Channels[0].EffectivePhysiologicalIdentity.PrimaryType);

        var baseline = new ChannelConfigurationProfile(
            "p1", "Legacy", "", ChannelConfigurationSource.User, "sig-1",
            [
                new ChannelConfigurationEntry(0, AcquisitionChannelKind.Reference, "Fp1", true, 0),
                new ChannelConfigurationEntry(1, AcquisitionChannelKind.Reference, "F3", true, 1),
            ],
            loaded.CreatedAtUtc, loaded.UpdatedAtUtc);
        var legacyFingerprint = ChannelConfigurationFingerprint.Create(baseline);
        Assert.Equal(legacyFingerprint, ChannelConfigurationFingerprint.Create(loaded));

        var withProxy = loaded with
        {
            Channels =
            [
                loaded.Channels[0] with { PhysiologicalIdentity = PhysiologicalChannelIdentity.Create("eeg", useAsEogProxy: true) },
                loaded.Channels[1],
            ],
        };
        Assert.NotEqual(legacyFingerprint, ChannelConfigurationFingerprint.Create(withProxy));
    }

    [Fact]
    public void Validation_rejects_incompatible_type_site_use_and_non_physiological_inputs()
    {
        var nonPhys = new ChannelConfigurationProfile(
            "p2", "Bad", "", ChannelConfigurationSource.User, "sig-2",
            [
                new ChannelConfigurationEntry(
                    0, AcquisitionChannelKind.Trigger, "Trig", false, 0,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("eeg")),
            ],
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        Assert.Throws<InvalidOperationException>(() => ChannelConfigurationValidation.Validate(nonPhys));

        var badSite = new ChannelConfigurationProfile(
            "p3", "BadSite", "", ChannelConfigurationSource.User, "sig-3",
            [
                new ChannelConfigurationEntry(
                    0, AcquisitionChannelKind.Reference, "Fp1", true, 0,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("eeg", site: "left_eye")),
            ],
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        Assert.Throws<InvalidOperationException>(() => ChannelConfigurationValidation.Validate(badSite));

        var badUse = new ChannelConfigurationProfile(
            "p4", "BadUse", "", ChannelConfigurationSource.User, "sig-4",
            [
                new ChannelConfigurationEntry(
                    0, AcquisitionChannelKind.Bipolar, "EOG_L", true, 0,
                    PhysiologicalIdentity: PhysiologicalChannelIdentity.Create("dedicated_eog", site: "left_eye", useAsEogProxy: true)),
            ],
            DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
        Assert.Throws<InvalidOperationException>(() => ChannelConfigurationValidation.Validate(badUse));
    }

    [Fact]
    public void Draft_mapper_detects_identity_only_dirty_state_and_excludes_dedicated_aux_from_montage_avg()
    {
        var device = new AcquisitionDeviceDescriptor(
            "dev", "Dev", null, [250],
            ChannelCapabilities:
            [
                new AcquisitionChannelCapability(0, AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannelCapability(1, AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannelCapability(2, AcquisitionChannelKind.Bipolar, "V"),
                new AcquisitionChannelCapability(3, AcquisitionChannelKind.Trigger, "V"),
            ]);
        var rows = ChannelDraftMapper.BuildRows(device, null);
        Assert.Equal(3, rows.Count); // Trigger with Unit=V excluded from editable physiological rows.
        rows[0].ElectrodeLabel = "Fp1";
        rows[0].IsEnabled = true;
        rows[1].ElectrodeLabel = "F3";
        rows[1].IsEnabled = true;
        rows[2].ElectrodeLabel = "EMG_Chin";
        rows[2].IsEnabled = true;

        var saved = ChannelDraftMapper.CreateProfileSnapshot(
            device, rows, "id-1", "Test", "", DateTimeOffset.UtcNow, DateTimeOffset.UtcNow,
            "REF", "GND", new ElectrodeMapLandmarkDraft());
        var baseline = ChannelDraftMapper.CreateSavedBaseline(saved, saved);

        rows[0].UseAsEogProxy = true;
        rows[2].PhysiologicalPrimaryType = PhysiologicalPrimaryTypes.Emg;
        rows[2].PhysiologicalSite = PhysiologicalSites.Chin;
        var edited = ChannelDraftMapper.CreateProfileSnapshot(
            device, rows, "id-1", "Test", "", DateTimeOffset.UtcNow, DateTimeOffset.UtcNow,
            "REF", "GND", new ElectrodeMapLandmarkDraft());
        Assert.False(ChannelDraftMapper.IsEquivalent(edited, baseline));

        // Dedicated EMG (even when IsSelectedForDisplay=true) is excluded from default AVG pool and rejected if forced.
        var (_, avgLabels, _) = MontageDraftRowBuilder.PrepareFixed(edited, null);
        Assert.Equal(["Fp1", "F3"], avgLabels);
        Assert.Throws<InvalidOperationException>(() => MontageValidation.Validate(
            edited,
            [
                new DerivedMontageChannel("Fp1-AVG", "Fp1", MontageNegativeKind.Mean, ["Fp1", "F3", "EMG_Chin"], 0),
                new DerivedMontageChannel("F3-AVG", "F3", MontageNegativeKind.Mean, ["Fp1", "F3", "EMG_Chin"], 1),
                new DerivedMontageChannel("EMG_Chin-AVG", "EMG_Chin", MontageNegativeKind.Mean, ["Fp1", "F3", "EMG_Chin"], 2),
            ],
            ["Fp1", "F3", "EMG_Chin"]));
    }

    [Fact]
    public async Task Research_project_import_preserves_structured_physiological_identity_from_labels_json()
    {
        var tempDir = Path.Combine(Path.GetTempPath(), "eeg_export_roundtrip_" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(tempDir);
        try
        {
            var edfPath = Path.Combine(tempDir, "recording.edf");
            File.WriteAllBytes(edfPath, [1, 2, 3, 4]);
            var sidecar = """
            {
              "exported_signal_sha256": "abc123",
              "hardware": {
                "channel_configuration_snapshot_json": { "Id": "c1", "Channels": [] }
              },
              "channels": [
                { "export_label": "Fp1", "source_label": "Fp1", "native_channel_index": 0, "kind": 1, "physiological_identity": { "primary_type": "eeg", "site": null, "secondary_uses": ["eog_proxy"] } },
                { "export_label": "EMG1", "source_label": "EMG1", "native_channel_index": 1, "kind": 2, "physiological_identity": { "primary_type": "emg", "site": "chin", "secondary_uses": [] } }
              ]
            }
            """;
            File.WriteAllText(edfPath + ".labels.json", sidecar, Encoding.UTF8);

            string? capturedIdentityJson = null;
            var handler = new StubHandler(async req =>
            {
                var body = await req.Content!.ReadAsStringAsync();
                capturedIdentityJson = body;
                return new HttpResponseMessage(HttpStatusCode.Created)
                {
                    Content = new StringContent("""{"project_id":"p","session_id":"s","subject_id":null,"recording_id":"r1","original_name":"recording.edf","extension":".edf","created_at":"2026-12-07T00:00:00Z","sfreq":250,"duration_s":1,"channels":["Fp1","EMG1"],"analysis_channels":["Fp1"],"channel_types":["eeg","emg"],"channel_units":["uV","uV"],"source_sha256":"abc","file_size_bytes":4}""", Encoding.UTF8, "application/json")
                };
            });
            var client = new HttpResearchProjectClient(new HttpClient(handler) { BaseAddress = new Uri("http://localhost/") });
            await client.ImportRecordingAsync("p", edfPath, "s", null, null, null, CancellationToken.None);
            Assert.NotNull(capturedIdentityJson);
            Assert.Contains("eog_proxy", capturedIdentityJson);
            Assert.Contains("chin", capturedIdentityJson);
        }
        finally
        {
            Directory.Delete(tempDir, true);
        }
    }

    private sealed class StubHandler(Func<HttpRequestMessage, Task<HttpResponseMessage>> fn) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) => fn(request);
    }

    [Fact]
    public void ChannelMappingTableView_resolves_row_template_styles_without_xaml_parse_exception()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                if (System.Windows.Application.Current is null)
                {
                    _ = new BrainPlatform.Desktop.App();
                }
                var rows = new[]
                {
                    new ChannelConfigurationDraftRow(0, "Reference", "V", "µV", "Fp1", true, 0, true),
                    new ChannelConfigurationDraftRow(1, "Bipolar", "V", "µV", "EOG_L", true, 1, true,
                        physiologicalIdentity: PhysiologicalChannelIdentity.Create("dedicated_eog", "left_eye")),
                    new ChannelConfigurationDraftRow(2, "Bipolar", "V", "µV", "EMG1", true, 2, true,
                        physiologicalIdentity: PhysiologicalChannelIdentity.Create("emg", "chin")),
                    new ChannelConfigurationDraftRow(3, "Trigger", "V", "V", "Trig", false, 3, false),
                };
                foreach (var r in rows)
                {
                    Assert.Equal(-1, ((System.Collections.IList)r.PrimaryTypeOptions).IndexOf("eeg"));
                    Assert.Equal(-1, ((System.Collections.IList)r.SiteOptions).IndexOf(""));
                }
                var choice = new BrainPlatform.Desktop.Modules.Review.Preprocessing.ArtifactReferenceChoice("Fp1", () => { }, primaryType: "eeg");
                Assert.Equal(-1, ((System.Collections.IList)choice.PrimaryTypeOptions).IndexOf("eeg"));
                Assert.Equal(-1, ((System.Collections.IList)choice.SiteOptions).IndexOf(""));

                var view = new ChannelDetailView
                {
                    DataContext = new
                    {
                        ChannelConfigurations = new
                        {
                            CanEditSignalDraft = true,
                            FilteredDraftRows = rows,
                            DraftRows = rows,
                            DraftEnabledCount = 3,
                        },
                    },
                };
                var host = new System.Windows.Window
                {
                    Content = view,
                    Width = 1200,
                    Height = 800,
                    ShowInTaskbar = false,
                    WindowStyle = System.Windows.WindowStyle.None,
                    Left = -32000,
                    Top = -32000,
                };
                host.Show();
                view.UpdateLayout();
                host.Close();
                Assert.True(view.ActualWidth > 0);
            }
            catch (Exception ex)
            {
                failure = ex;
            }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(failure).Throw();
    }
}

using BrainPlatform.Desktop.Modules.Acquisition.Contracts;
using BrainPlatform.Desktop.Modules.Algorithms.Contracts;
using BrainPlatform.Desktop.Modules.Montages.Domain;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.Storage;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using BrainPlatform.Desktop.Modules.Review.Montages;
using BrainPlatform.Desktop.Modules.Review.Playback;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Montages;

public sealed class ChannelIdentityAndMontageUnificationTests
{
    [Fact]
    public void Import_row_preserves_bipolar_le_and_aux_defaults()
    {
        var fp1 = new RecordingImportChannelRow(new EdfBdfImportChannel(0, "EEG Fp1", "EEG", "uV", -100, 100, "-32768", "32767", "", 250, 250));
        fp1.ApplySuggestion(new ImportChannelSuggestion(fp1.Channel, "eeg", "Fp1", "Fp1", false, true, "Fp1-REF"));
        Assert.Equal("Fp1", fp1.PreviewMontageLabel);
        Assert.True(fp1.TryValidateElectrode(out _));

        var eFp1 = new RecordingImportChannelRow(new EdfBdfImportChannel(1, "E FP1-Ref", "EEG", "uV", -100, 100, "-32768", "32767", "", 250, 250));
        eFp1.ApplySuggestion(new ImportChannelSuggestion(eFp1.Channel, "eeg", "Fp1", "Fp1-Ref", false, true, "Fp1-REF"));
        Assert.Equal("Fp1-Ref", eFp1.PreviewMontageLabel);

        var fp1Le = new RecordingImportChannelRow(new EdfBdfImportChannel(2, "Fp1-LE", "EEG", "uV", -100, 100, "-32768", "32767", "", 250, 250));
        fp1Le.ApplySuggestion(new ImportChannelSuggestion(fp1Le.Channel, "eeg", "Fp1", "Fp1-LE", false, true));
        Assert.Equal("Fp1-LE", fp1Le.PreviewMontageLabel);

        var bip = new RecordingImportChannelRow(new EdfBdfImportChannel(3, "Fp1-F7", "EEG", "uV", -100, 100, "-32768", "32767", "", 250, 250));
        bip.ApplySuggestion(new ImportChannelSuggestion(bip.Channel, "eeg", "Fp1 / F7", "Fp1-F7", true, true));
        Assert.True(bip.IsOriginalBipolar);
        Assert.Equal("Fp1-F7", bip.PreviewMontageLabel);
        bip.ScientificLabel = "Fp1";
        Assert.False(bip.TryValidateElectrode(out _));
        Assert.Equal("待确认", bip.PreviewMontageLabel);

        var ekg = new RecordingImportChannelRow(new EdfBdfImportChannel(4, "EKG1", "ECG", "uV", -100, 100, "-32768", "32767", "", 250, 250));
        ekg.ApplySuggestion(new ImportChannelSuggestion(ekg.Channel, "ecg", null, "原始信号", false, false));
        Assert.Equal("未指定", ekg.ScientificLabel);
        Assert.Equal("原始信号", ekg.PreviewMontageLabel);
        Assert.True(ekg.TryValidateElectrode(out _));
    }

    [Theory]
    [InlineData("SPO2", "%", "auxiliary", false, false)]
    [InlineData("HR", "bpm", "auxiliary", false, false)]
    [InlineData("1", "uV", "unconfirmed", false, true)]
    public void Import_row_applies_server_role_without_inventing_an_electrode(
        string label, string unit, string detectedRole, bool visible, bool roleEditable)
    {
        var row = new RecordingImportChannelRow(new EdfBdfImportChannel(0, label, "", unit, 0, 100, "0", "32767", "", 1, 1));
        row.ApplySuggestion(new ImportChannelSuggestion(label, detectedRole, null, "原始信号", false, visible));

        Assert.Equal(detectedRole, row.Role);
        Assert.Equal("unconfirmed", row.ImportRole);
        Assert.Equal("未指定", row.ScientificLabel);
        Assert.Equal(roleEditable, row.CanEditRole);
        Assert.Equal(visible, row.ShowInReview);
        Assert.True(row.TryValidateElectrode(out _));
    }

    [Fact]
    public void Historical_montage_deduplicate_keeps_same_name_different_formulas()
    {
        var a = new HistoricalMontageDescriptor(
            "m-1", "v1", "fp1", "Custom", false, true, null,
            [new HistoricalMontageOutput("out", "out", "Fp1", "V", true, null, new HistoricalMontageFormula("Fp1", "channel", ["F7"]))]);
        var b = new HistoricalMontageDescriptor(
            "m-2", "v1", "fp2", "Custom", false, true, null,
            [new HistoricalMontageOutput("out", "out", "Fp1", "V", true, null, new HistoricalMontageFormula("Fp1", "channel", ["F3"]))]);

        var result = HistoricalMontageCatalogue.Deduplicate([a, b]);
        Assert.Equal(2, result.Count);
    }

    [Fact]
    public void Montage_display_projector_passes_through_duplicate_raw_labels_when_montage_is_null()
    {
        var manifest = new LocalRawRecordingManifest(
            Guid.NewGuid(), "edf-bdf", "V", "imported", ".edf", 100, -1, DateTimeOffset.UtcNow,
            [
                new AcquisitionChannel(0, 0, "Fp1", AcquisitionChannelKind.Reference, "V"),
                new AcquisitionChannel(1, 1, "Fp1", AcquisitionChannelKind.Reference, "V"),
            ],
            new AcquisitionProjectContext("p", "p", "Project", "", ""),
            new Dictionary<string, string>());
        var window = new RecordingReviewWindow(
            0, 0, 0.02,
            [new RecordingReviewSegment(0, 2, 2, [1.0, 3.0, 2.0, 4.0])]);

        var projected = MontageDisplayProjector.Project(window, manifest, null);
        Assert.Single(projected);
        Assert.Equal(2, projected[0].Channels.Count);
        Assert.Equal([1.0, 2.0], projected[0].Channels[0].Values);
        Assert.Equal([3.0, 4.0], projected[0].Channels[1].Values);
    }

    [Fact]
    public void Workspace_montage_selection_notify_identity_changed_bumps_revision_and_clears_confirmation()
    {
        var selection = new WorkspaceMontageSelection<object>("rec-1", null, []);
        Assert.True(selection.SelectInput(null, "confirm-common-abc"));
        var revBefore = selection.Revision;

        var after = selection.NotifyIdentityChanged(clearConfirmedRawReference: true);
        Assert.Equal(revBefore + 1, after.Revision);
        Assert.Null(after.ConfirmedRawId);
    }
}

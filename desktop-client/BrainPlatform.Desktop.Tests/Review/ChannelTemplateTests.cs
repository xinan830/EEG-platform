using BrainPlatform.Desktop.Modules.Projects.Storage;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using BrainPlatform.Desktop.Modules.Projects.Views;
using System.Text.Json;
using System.IO;
using Xunit;

namespace BrainPlatform.Desktop.Tests.Review;

public class ChannelTemplateTests
{
    private static RecordingImportChannelRow Row(string label)
    {
        var row = new RecordingImportChannelRow(new EdfBdfImportChannel(0, label, "EEG", "uV",
            -100, 100, "-32768", "32767", "", 250, 250));
        row.ApplySuggestion(new ImportChannelSuggestion(label, "eeg", label, label, false, true, label + "-REF"));
        return row;
    }

    [Fact]
    public void Template_checks_every_channel_before_edit_and_preserves_original_label()
    {
        var source = Row("F3");
        source.ScientificLabel = "C3";
        source.UseAsEogProxy = true;
        source.ShowInReview = false;
        var template = JsonSerializer.Deserialize<ChannelTemplate>(
            JsonSerializer.Serialize(ChannelTemplate.Capture([source, Row("O1")])))!;
        var target = Row("F3");
        Assert.Throws<InvalidDataException>(() => template.ApplyTo([target, Row("O2")]));
        var duplicate = template with { Rows = [template.Rows[0], template.Rows[1] with { Label = "c3" }] };
        Assert.Throws<InvalidDataException>(() => duplicate.ApplyTo([target, Row("O1")]));
        Assert.Equal("F3", target.ScientificLabel);
        Assert.Equal(1, template.ApplyTo([target, Row("O1")]));
        Assert.Equal("F3", target.Channel);
        Assert.Equal("C3", target.ScientificLabel);
        Assert.True(target.UseAsEogProxy);
        Assert.False(target.ShowInReview);
    }
}

using System.Globalization;
using System.Text;
using BrainPlatform.Desktop.Modules.Projects.Storage;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class EdfBdfImportPreviewReaderTests
{
    [Theory]
    [InlineData(".edf", 2)]
    [InlineData(".bdf", 3)]
    public void PreviewReadsRecordingAndPerSignalHeaderWithoutDecodingSamples(string extension, int bytesPerSample)
    {
        var path = Path.Combine(Path.GetTempPath(), $"{Guid.NewGuid():N}{extension}");
        try
        {
            File.WriteAllBytes(path, BuildFile(bytesPerSample));

            var preview = new EdfBdfImportPreviewReader().Read(path);

            Assert.Equal(extension[1..].ToUpperInvariant(), preview.Format);
            Assert.Contains("EDF+", preview.RecordingMode);
            Assert.Equal(200, preview.CommonSamplingRateHz);
            Assert.Equal(1, preview.RecordCount);
            Assert.Equal(2, preview.DurationSeconds);
            Assert.Equal("C4-A1", preview.Channels[0].Label);
            Assert.Equal("uV", preview.Channels[0].Unit);
            Assert.Equal(-25, preview.Channels[0].PhysicalMin);
            Assert.Equal(25, preview.Channels[0].PhysicalMax);
            Assert.True(preview.Channels[0].CanCalibrate);
            Assert.Equal("EDF Annotations", preview.Channels[1].Label);
            Assert.False(preview.Channels[1].CanCalibrate);
        }
        finally { File.Delete(path); }
    }

    private static byte[] BuildFile(int bytesPerSample)
    {
        const int channelCount = 2;
        var fixedHeader = string.Concat(
            Field("0", 8), Field("", 80), Field("Startdate 01-JAN-2026", 80),
            Field("01.01.26", 8), Field("00.00.00", 8), Field("768", 8), Field("EDF+C", 44),
            Field("1", 8), Field("2", 8), Field(channelCount.ToString(CultureInfo.InvariantCulture), 4));
        var signalHeader = string.Concat(
            Group(["C4-A1", "EDF Annotations"], 16),
            Group(["", ""], 80),
            Group(["uV", ""], 8),
            Group(["-25", "-1"], 8),
            Group(["25", "1"], 8),
            Group(["-32768", "-32768"], 8),
            Group(["32767", "32767"], 8),
            Group(["HP:0.3Hz", ""], 80),
            Group(["400", "57"], 8),
            Group(["", ""], 32));
        var header = Encoding.ASCII.GetBytes(fixedHeader + signalHeader);
        var recordBytes = (400 + 57) * bytesPerSample;
        return [.. header, .. new byte[recordBytes]];
    }

    private static string Group(IEnumerable<string> values, int width) => string.Concat(values.Select(value => Field(value, width)));
    private static string Field(string value, int width) => value.PadRight(width)[..width];
}

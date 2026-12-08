using System.Globalization;
using System.IO;
using System.Text;

namespace BrainPlatform.Desktop.Modules.Projects.Storage;

public sealed record EdfBdfImportPreview(
    string Format,
    string RecordingMode,
    string StartDate,
    string StartTime,
    int RecordCount,
    double RecordDurationSeconds,
    double DurationSeconds,
    IReadOnlyList<EdfBdfImportChannel> Channels)
{
    public double? CommonSamplingRateHz => Channels.Where(channel => !channel.IsAnnotation)
        .Select(channel => channel.SamplingRateHz).Distinct().Count() == 1
        ? Channels.FirstOrDefault(channel => !channel.IsAnnotation)?.SamplingRateHz
        : null;
}

public sealed record EdfBdfImportChannel(
    int Index,
    string Label,
    string Transducer,
    string Unit,
    double PhysicalMin,
    double PhysicalMax,
    string DigitalMin,
    string DigitalMax,
    string Prefilter,
    int SamplesPerRecord,
    double SamplingRateHz)
{
    public bool CanCalibrate => Unit.Trim().ToLowerInvariant() is "v" or "mv" or "uv" or "µv" or "μv" or "nv";
    public bool IsAnnotation => Label.Contains("annotations", StringComparison.OrdinalIgnoreCase);
}

public sealed class EdfBdfImportPreviewReader
{
    private const int FixedHeaderBytes = 256;
    private const int SignalHeaderBytes = 256;

    public EdfBdfImportPreview Read(string path)
    {
        var extension = Path.GetExtension(path);
        var isBdf = extension.Equals(".bdf", StringComparison.OrdinalIgnoreCase);
        if (!isBdf && !extension.Equals(".edf", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("只支持 EDF/BDF 文件预览。");

        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        var fixedHeader = new byte[FixedHeaderBytes];
        stream.ReadExactly(fixedHeader);
        var headerBytes = ParseInt(fixedHeader, 184, 8, "头长度");
        var declaredRecords = ParseInt(fixedHeader, 236, 8, "数据记录数");
        var recordDuration = ParseDouble(fixedHeader, 244, 8, "数据记录时长");
        var channelCount = ParseInt(fixedHeader, 252, 4, "信号通道数");
        var recordingMode = Encoding.ASCII.GetString(fixedHeader, 192, 44).Trim();
        if (channelCount is <= 0 or > 9999 || recordDuration <= 0 ||
            headerBytes != checked(FixedHeaderBytes + channelCount * SignalHeaderBytes))
            throw new InvalidDataException("EDF/BDF 固定头中的通道数、头长度或记录时长无效。");

        var header = new byte[headerBytes];
        Buffer.BlockCopy(fixedHeader, 0, header, 0, FixedHeaderBytes);
        stream.ReadExactly(header.AsSpan(FixedHeaderBytes));
        var fields = ReadSignalFields(header.AsSpan(FixedHeaderBytes), channelCount);
        var bytesPerSample = isBdf ? 3L : 2L;
        var bytesPerRecord = fields.SamplesPerRecord.Sum(count => checked((long)count * bytesPerSample));
        if (bytesPerRecord <= 0 || stream.Length < headerBytes || (stream.Length - headerBytes) % bytesPerRecord != 0)
            throw new InvalidDataException("EDF/BDF 数据记录长度与文件大小不匹配。");
        var actualRecords = checked((int)((stream.Length - headerBytes) / bytesPerRecord));
        var recordCount = declaredRecords >= 0 ? declaredRecords : actualRecords;
        if (recordCount != actualRecords)
            throw new InvalidDataException("EDF/BDF 头声明的数据记录数与文件内容不匹配。");

        var channels = Enumerable.Range(0, channelCount).Select(index => new EdfBdfImportChannel(
            index,
            fields.Labels[index],
            fields.Transducers[index],
            fields.Units[index],
            ParsePhysical(fields.PhysicalMins[index]),
            ParsePhysical(fields.PhysicalMaxs[index]),
            fields.DigitalMins[index],
            fields.DigitalMaxs[index],
            fields.Prefilters[index],
            fields.SamplesPerRecord[index],
            fields.SamplesPerRecord[index] / recordDuration)).ToArray();

        return new EdfBdfImportPreview(isBdf ? "BDF" : "EDF", recordingMode,
            ReadText(fixedHeader, 168, 8), ReadText(fixedHeader, 176, 8), recordCount,
            recordDuration, recordCount * recordDuration, channels);
    }

    private static SignalFields ReadSignalFields(ReadOnlySpan<byte> header, int count)
    {
        var fields = new SignalFields();
        fields.Labels = ReadNextGroup(header, ref fields.Offset, count, 16);
        fields.Transducers = ReadNextGroup(header, ref fields.Offset, count, 80);
        fields.Units = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.PhysicalMins = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.PhysicalMaxs = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.DigitalMins = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.DigitalMaxs = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.Prefilters = ReadNextGroup(header, ref fields.Offset, count, 80);
        var sampleFields = ReadNextGroup(header, ref fields.Offset, count, 8);
        fields.SamplesPerRecord = sampleFields.Select(value =>
            int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out var count) && count > 0
                ? count : throw new InvalidDataException("每个数据记录的样本数无效。")).ToArray();
        _ = ReadNextGroup(header, ref fields.Offset, count, 32);
        if (fields.Offset != header.Length) throw new InvalidDataException("EDF/BDF 信号头长度无效。");
        return fields;
    }

    private static string[] ReadNextGroup(ReadOnlySpan<byte> header, ref int offset, int count, int width)
    {
        var size = checked(count * width);
        if (offset + size > header.Length) throw new InvalidDataException("EDF/BDF 信号头不完整。");
        var values = new string[count];
        for (var index = 0; index < count; index++)
            values[index] = Encoding.ASCII.GetString(header.Slice(offset + index * width, width)).Trim();
        offset += size;
        return values;
    }

    private static int ParseInt(byte[] header, int offset, int width, string name) =>
        int.TryParse(ReadText(header, offset, width), NumberStyles.Integer, CultureInfo.InvariantCulture, out var value)
            ? value : throw new InvalidDataException($"EDF/BDF {name}无效。");

    private static double ParseDouble(byte[] header, int offset, int width, string name) =>
        ParseDouble(ReadText(header, offset, width), name);

    private static double ParseDouble(string text, string name) =>
        double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) && double.IsFinite(value)
            ? value : throw new InvalidDataException($"EDF/BDF {name}无效。");

    private static double ParsePhysical(string text) =>
        double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ? value : double.NaN;

    private static string ReadText(byte[] header, int offset, int width) =>
        Encoding.ASCII.GetString(header, offset, width).Trim();

    private sealed class SignalFields
    {
        public int Offset;
        public string[] Labels { get; set; } = [];
        public string[] Transducers { get; set; } = [];
        public string[] Units { get; set; } = [];
        public string[] PhysicalMins { get; set; } = [];
        public string[] PhysicalMaxs { get; set; } = [];
        public string[] DigitalMins { get; set; } = [];
        public string[] DigitalMaxs { get; set; } = [];
        public string[] Prefilters { get; set; } = [];
        public int[] SamplesPerRecord { get; set; } = [];
    }
}

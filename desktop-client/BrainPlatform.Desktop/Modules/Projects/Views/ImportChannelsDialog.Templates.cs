using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

public partial class ImportChannelsDialog
{
    private const string TemplateFilter = "通道配置模板 (*.channels.json)|*.channels.json";

    private void SaveTemplate(object sender, RoutedEventArgs e)
    {
        if (!ValidateRows()) return;
        var dialog = new SaveFileDialog { Filter = TemplateFilter, DefaultExt = ".channels.json" };
        if (dialog.ShowDialog(this) != true) return;
        RunTemplateAction(() =>
        {
            var bytes = JsonSerializer.SerializeToUtf8Bytes(ChannelTemplate.Capture(signals));
            if (!dialog.FileName.EndsWith(".channels.json", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("请使用 .channels.json 作为模板文件后缀。");
            if (bytes.Length > 4_194_304) throw new InvalidDataException("模板超过 4 MB。");
            File.WriteAllBytes(dialog.FileName, bytes);
            return "模板已保存，不含共同参考、校准或波形数据。";
        });
    }

    private void LoadTemplate(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog { Filter = TemplateFilter };
        if (dialog.ShowDialog(this) != true) return;
        RunTemplateAction(() =>
        {
            using var file = File.OpenRead(dialog.FileName);
            if (file.Length > 4_194_304) throw new InvalidDataException("模板超过 4 MB。");
            var template = JsonSerializer.Deserialize<ChannelTemplate>(file)
                ?? throw new InvalidDataException("模板为空。");
            var count = template.ApplyTo(signals);
            SharedReference.IsChecked = false;
            ReferenceStatus.Text = "请依据本次采集记录重新确认共同参考";
            return $"已载入模板，修改 {count} 行。请复核后应用设置。";
        });
    }

    private void RunTemplateAction(Func<string> action)
    {
        try
        {
            var message = action();
            Status.Foreground = Brushes.DarkSlateGray;
            Status.Text = message;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException or JsonException)
        {
            Status.Foreground = Brushes.Firebrick;
            Status.Text = ex is JsonException ? "无法解析通道配置模板，请检查文件格式。" : ex.Message;
        }
    }
}

internal sealed record ChannelTemplate(int Version, ChannelTemplate.Entry[] Rows)
{
    internal sealed record Entry(string Channel, string Unit, bool Bipolar, bool Editable,
        string Label, string Role, string Site, bool Proxy, bool Visible)
    {
        internal static Entry From(RecordingImportChannelRow row) =>
            new(row.Channel, row.SourceUnit, row.IsOriginalBipolar, row.CanEditRole,
                row.ScientificLabel, row.Role, row.Site, row.UseAsEogProxy, row.ShowInReview);
    }

    internal static ChannelTemplate Capture(RecordingImportChannelRow[] signals)
    {
        if (signals.Any(r => string.IsNullOrWhiteSpace(r.Channel)) ||
            signals.DistinctBy(r => r.Channel.Trim(), StringComparer.OrdinalIgnoreCase).Count() != signals.Length)
            throw new InvalidDataException("原始通道标签为空或重复，无法可靠复用模板。");
        return new(1, signals.Select(Entry.From).ToArray());
    }

    internal int ApplyTo(RecordingImportChannelRow[] signals)
    {
        if (Version != 1 || Rows is null || Rows.Length != signals.Length)
            throw new InvalidDataException("模板版本或通道数量不匹配。");
        var before = Capture(signals);
        var electrodes = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < signals.Length; i++)
        {
            var r = signals[i];
            var t = Rows[i];
            if (t is null || t.Channel != r.Channel || t.Unit != r.SourceUnit ||
                t.Bipolar != r.IsOriginalBipolar || t.Editable != r.CanEditRole)
                throw new InvalidDataException($"第 {i+1} 行 {r.Channel} 的标签、单位或类型不匹配，未应用模板。");
            if (t.Label is null || t.Role is null || !r.RoleOptions.ContainsKey(t.Role) ||
                (!r.CanEditRole && (t.Role != r.Role || t.Label != r.ScientificLabel)) ||
                (t.Proxy && (!r.CanEditRole || t.Role != "eeg")) ||
                !r.AcceptsTemplateSite(t.Role, t.Site))
                throw new InvalidDataException($"第 {i+1} 行 {r.Channel} 的身份或部位无效。");
            if (!r.TryValidateElectrode(t.Role, t.Label, out var error))
                throw new InvalidDataException(error);
            if (t.Role == "eeg" && !electrodes.Add(t.Label.Trim()))
                throw new InvalidDataException($"模板中存在重复的 EEG 电极 {t.Label}，未应用模板。");
        }
        var changed = 0;
        for (int i = 0; i < signals.Length; i++)
        {
            var t = Rows[i];
            if (before.Rows[i] == t) continue;
            var r = signals[i];
            r.Role = t.Role;
            r.ScientificLabel = t.Label;
            r.Site = t.Site;
            r.UseAsEogProxy = t.Proxy;
            r.ShowInReview = t.Visible;
            changed++;
        }
        return changed;
    }
}

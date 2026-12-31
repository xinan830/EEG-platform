using System.Windows;
using BrainPlatform.Desktop.Modules.Projects.Api;

namespace BrainPlatform.Desktop.Modules.Projects.Views;

internal static class RecordingChannelEditor
{
    public static async Task<bool> EditAsync(Window owner, IResearchProjectClient client, string id, bool reviewing)
    {
        var settings = await client.GetChannelSettingsAsync(id, CancellationToken.None);
        if (!owner.IsLoaded) return false;
        var signals = settings.Rows.Select((channel, i) => new RecordingImportChannelRow(channel, i)).ToArray();
        var original = signals.Select(r => (r.ScientificLabel, r.Role, r.ShowInReview, r.Site, r.UseAsEogProxy)).ToArray();
        var dialog = new ImportChannelsDialog(signals, settings.SharedReference) { Owner = owner };
        if (dialog.ShowDialog() != true) return false;
        if (settings.SharedReference == dialog.DeclareSharedReference &&
            signals.Select(r => (r.ScientificLabel, r.Role, r.ShowInReview, r.Site, r.UseAsEogProxy)).SequenceEqual(original)) return false;

        var warning = reviewing ? "保存后将重新打开回溯，当前分析面板将关闭。\n" : "";
        if (dialog.DeclareSharedReference != settings.SharedReference ||
            signals.Where((r, i) => r.Role != original[i].Role || r.ScientificLabel != original[i].ScientificLabel ||
                r.Site != original[i].Site || r.UseAsEogProxy != original[i].UseAsEogProxy).Any())
            warning += "通道身份或参考变更后，请按新配置重新计算。历史结果仍对应原配置。\n";
        if (warning.Length > 0 && MessageBox.Show(owner, warning + "确定保存吗？", "通道与参考",
                MessageBoxButton.OKCancel, MessageBoxImage.Information) != MessageBoxResult.OK) return false;
        var rows = signals.Select((r, i) => settings.Rows[i] with
        {
            Name = r.ScientificLabel.Trim(), Role = r.ImportRole, Visible = r.ShowInReview,
            Site = r.Site, UseAsEogProxy = r.UseAsEogProxy,
        }).ToArray();
        var result = await client.SaveChannelSettingsAsync(id,
            settings with { Rows = rows, SharedReference = dialog.DeclareSharedReference }, CancellationToken.None);
        return result.Changed;
    }
}

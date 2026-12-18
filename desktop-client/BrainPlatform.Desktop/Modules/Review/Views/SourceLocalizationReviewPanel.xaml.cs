using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SourceLocalizationReviewPanel : UserControl
{
    public SourceLocalizationReviewPanel()
    {
        InitializeComponent();
    }

    private void OnExportMenuClick(object sender, RoutedEventArgs e)
    {
        if (sender is not Button { ContextMenu: { } menu } button) return;
        menu.PlacementTarget = button;
        menu.Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom;
        menu.DataContext = DataContext;
        menu.IsOpen = true;
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        if (!card.SourceLocalizationAnalysis.TryCreateExportSnapshot(out var snapshot, requireNonGapFrame: false) ||
            snapshot is null)
            return;

        var dialog = new SaveFileDialog
        {
            Title = "导出标准模板源定位统计表 (CSV)",
            Filter = "CSV 文件 (*.csv)|*.csv",
            FileName = $"source_localization_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog() != true) return;
        if (card.SourceLocalizationAnalysis.ExportGeneration != snapshot.ExportGeneration) return;

        var csv = card.SourceLocalizationAnalysis.BuildCsvContent(snapshot);
        File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(true));
    }

    private async void OnExportImageClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        if (!card.SourceLocalizationAnalysis.TryCreateExportSnapshot(out var snapshot, requireNonGapFrame: true) ||
            snapshot is null)
            return;

        var dialog = new SaveFileDialog
        {
            Title = "导出标准模板源定位皮层图 (PNG)",
            Filter = "PNG 图像 (*.png)|*.png",
            FileName = $"source_localization_{DateTime.Now:yyyyMMdd_HHmmss}.png",
        };
        if (dialog.ShowDialog() != true) return;
        if (card.SourceLocalizationAnalysis.ExportGeneration != snapshot.ExportGeneration) return;

        var pngBytes = await CortexViewer.CapturePngAsync();
        if (card.SourceLocalizationAnalysis.ExportGeneration != snapshot.ExportGeneration) return;
        if (pngBytes is null)
        {
            MessageBox.Show("未生成模板截图。请返回标准模板视图后重试。", "导出源定位图");
            return;
        }

        await File.WriteAllBytesAsync(dialog.FileName, pngBytes);
        var sidecar = card.SourceLocalizationAnalysis.BuildPngSidecarText(snapshot);
        await File.WriteAllTextAsync(dialog.FileName + ".provenance.txt", sidecar, new UTF8Encoding(true));
    }
}

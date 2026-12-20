using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using BrainPlatform.Desktop.Modules.Review.ViewModels;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class SpecparamReviewAnalysisPanel : UserControl
{
    public SpecparamReviewAnalysisPanel()
    {
        InitializeComponent();
        ExponentTopomap.ChannelSelected += OnTopomapChannelSelected;
    }

    private SpecparamReviewAnalysisViewModel? ResolveAnalysis() =>
        (DataContext as ReviewAnalysisCardViewModel)?.SpecparamAnalysis
        ?? (DataContext as RecordingReviewViewModel)?.SpecparamAnalysis;

    private void OnTopomapChannelSelected(string channel)
    {
        if (ResolveAnalysis() is { } analysis)
            analysis.SelectedChannel = channel;
    }

    private void OnExportPngClick(object sender, RoutedEventArgs e)
    {
        var analysis = ResolveAnalysis();
        if (analysis is null || !analysis.CanExport) return;
        var snapshotCsv = analysis.BuildCsvContent();

        var dialog = new SaveFileDialog
        {
            Title = "导出 FOOOF 谱分解看板图像",
            Filter = "PNG 图像 (*.png)|*.png",
            FileName = $"specparam-fooof-{DateTime.Now:yyyyMMdd-HHmmss}.png",
        };
        if (dialog.ShowDialog() != true) return;
        if (!analysis.CanExport || analysis.BuildCsvContent() != snapshotCsv) return;

        DashboardRoot.UpdateLayout();
        var width = Math.Max(1, (int)Math.Ceiling(DashboardRoot.ActualWidth));
        var height = Math.Max(1, (int)Math.Ceiling(DashboardRoot.ActualHeight));
        const double scale = 2.0;
        var rtb = new RenderTargetBitmap(
            (int)Math.Ceiling(width * scale),
            (int)Math.Ceiling(height * scale),
            96 * scale,
            96 * scale,
            PixelFormats.Pbgra32);
        rtb.Render(DashboardRoot);

        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(rtb));
        using var stream = File.Create(dialog.FileName);
        encoder.Save(stream);
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        var analysis = ResolveAnalysis();
        if (analysis is null || !analysis.CanExport) return;
        var csv = analysis.BuildCsvContent();
        if (string.IsNullOrEmpty(csv)) return;

        var dialog = new SaveFileDialog
        {
            Title = "导出 FOOOF 周期与非周期参数表 (CSV)",
            Filter = "CSV 文件 (*.csv)|*.csv",
            FileName = $"specparam-fooof-{DateTime.Now:yyyyMMdd-HHmmss}.csv",
        };
        if (dialog.ShowDialog() != true) return;
        if (!analysis.CanExport || analysis.BuildCsvContent() != csv) return;

        File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
    }
}

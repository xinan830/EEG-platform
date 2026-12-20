using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class PacReviewAnalysisPanel : UserControl
{
    public PacReviewAnalysisPanel()
    {
        InitializeComponent();
        PacHeatmap.CellSelected += (_, coords) =>
        {
            if (DataContext is ReviewAnalysisCardViewModel card)
                card.PacAnalysis.SelectCell(coords.PhaseIndex, coords.AmpIndex);
        };
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        var analysis = card.PacAnalysis;
        if (!analysis.CanExport) return;
        var csv = analysis.BuildCsvContent();
        if (string.IsNullOrEmpty(csv)) return;

        var dialog = new SaveFileDialog
        {
            Title = "导出 PAC 相位—幅值耦合 CSV",
            Filter = "CSV 数据文件 (*.csv)|*.csv",
            FileName = $"pac_tort_mi_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog(Window.GetWindow(this)) == true)
        {
            if (!analysis.CanExport || analysis.BuildCsvContent() != csv) return;
            File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
        }
    }
}

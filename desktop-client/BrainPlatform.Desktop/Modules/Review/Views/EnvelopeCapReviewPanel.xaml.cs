using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class EnvelopeCapReviewPanel : UserControl
{
    public EnvelopeCapReviewPanel()
    {
        InitializeComponent();
        StateRibbon.BinSelected += async (_, hit) =>
        {
            if (DataContext is not ReviewAnalysisCardViewModel card) return;
            if (hit.StateId is { } sid)
                card.EnvelopeCapAnalysis.SelectedStateId = sid;
            await card.Owner.SeekAsync(hit.CenterSeconds);
        };
    }

    private void OnStateRowClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is ReviewAnalysisCardViewModel card && sender is Button { Tag: int sid })
            card.EnvelopeCapAnalysis.SelectedStateId = sid;
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        var analysis = card.EnvelopeCapAnalysis;
        if (!analysis.CanExport) return;
        var csv = analysis.BuildCsvContent();
        if (string.IsNullOrEmpty(csv)) return;

        var dialog = new SaveFileDialog
        {
            Title = "导出探索性包络 CAP 状态 CSV",
            Filter = "CSV 数据文件 (*.csv)|*.csv",
            FileName = $"envelope_cap_{analysis.SelectedBand}_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog(Window.GetWindow(this)) == true)
        {
            if (!analysis.CanExport || analysis.BuildCsvContent() != csv) return;
            File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
        }
    }
}

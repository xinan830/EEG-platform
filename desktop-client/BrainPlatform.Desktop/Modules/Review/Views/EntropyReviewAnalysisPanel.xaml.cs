using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using BrainPlatform.Desktop.Modules.Review.Analysis;
using Microsoft.Win32;

namespace BrainPlatform.Desktop.Modules.Review.Views;

public partial class EntropyReviewAnalysisPanel : UserControl
{
    public EntropyReviewAnalysisPanel()
    {
        InitializeComponent();
        EntropyTopomap.ChannelSelected += (_, channel) =>
        {
            if (DataContext is ReviewAnalysisCardViewModel card)
                card.EntropyAnalysis.SelectedChannel = channel;
        };
    }

    private void OnExportCsvClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is not ReviewAnalysisCardViewModel card) return;
        var analysis = card.EntropyAnalysis;
        if (!analysis.CanExport) return;
        var csv = analysis.BuildCsvContent();
        if (string.IsNullOrEmpty(csv)) return;

        var dialog = new SaveFileDialog
        {
            Title = "导出 EEG 熵值与复杂度 CSV",
            Filter = "CSV 数据文件 (*.csv)|*.csv",
            FileName = $"entropy_{analysis.SelectedMetric}_{DateTime.Now:yyyyMMdd_HHmmss}.csv",
        };
        if (dialog.ShowDialog(Window.GetWindow(this)) == true)
        {
            if (!analysis.CanExport || analysis.BuildCsvContent() != csv) return;
            File.WriteAllText(dialog.FileName, csv, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
        }
    }
}

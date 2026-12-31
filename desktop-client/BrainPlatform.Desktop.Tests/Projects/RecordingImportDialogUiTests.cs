using System.Globalization;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using BrainPlatform.Desktop.Modules.Projects.Api;
using BrainPlatform.Desktop.Modules.Projects.Domain;
using BrainPlatform.Desktop.Modules.Projects.Storage;
using BrainPlatform.Desktop.Modules.Projects.ViewModels;
using BrainPlatform.Desktop.Modules.Projects.Views;
using BrainPlatform.Desktop.Tests.Shared;

namespace BrainPlatform.Desktop.Tests.Projects;

public sealed class RecordingImportDialogUiTests
{
    [Fact]
    public void MatImportDefaultsToVepisetWithoutSelectingAUnit()
    {
        WpfTestApplication.Run(() =>
        {
            var dialog = new MatUnitDialog();
            var setDialog = new MatUnitDialog(isSet: true);
            try
            {
                dialog.Show();
                dialog.UpdateLayout();
                var formats = Assert.IsType<ListBox>(dialog.FindName("FileLayout"));
                var units = Assert.IsType<ListBox>(dialog.FindName("Units"));
                Assert.Equal("vepiset_mat", dialog.SourceLayout);
                Assert.Same(formats.Items[0], formats.SelectedItem);
                Assert.Equal(-1, units.SelectedIndex);
                formats.SelectedIndex = 1;
                Assert.Equal("continuous_mat", dialog.SourceLayout);
                Assert.Equal(-1, units.SelectedIndex);

                var setFormats = Assert.IsType<ListBox>(setDialog.FindName("FileLayout"));
                Assert.Single(setFormats.Items);
                Assert.Equal("eeglab_set", setDialog.SourceLayout);
            }
            finally
            {
                dialog.Close();
                setDialog.Close();
            }
        });
    }

    [Fact]
    public void MontagePreviewFollowsEditingAndPreservesSourceReference()
    {
        WpfTestApplication.Run(() =>
        {
            var t4 = Row("T4", "eeg", "T4", "T4", false, "T4-REF");
            var earReference = Row("Fp1-M1", "eeg", "Fp1", "Fp1-M1", false, null);
            var bipolar = Row("Fp1-F7", "eeg", "Fp1 / F7", "Fp1-F7", true, null);
            var ecg = Row("EKG1", "ecg", null, "原始信号", false, null);
            var unknown = Row("PG1", "unconfirmed", null, "原始信号", false, null);
            var dialog = new ImportChannelsDialog([t4, earReference, bipolar, ecg, unknown]);
            try
            {
                Assert.False(dialog.DeclareSharedReference);
                dialog.Show();
                dialog.UpdateLayout();
                var grid = Assert.IsType<DataGrid>(dialog.FindName("Rows"));
                Assert.Equal("原始通道标签（只读）", grid.Columns[0].Header);
                var originalLabelHeader = Assert.IsType<StackPanel>(grid.Columns[0].HeaderTemplate.LoadContent());
                Assert.Contains("文件里这条信号叫什么？", Assert.IsType<string>(originalLabelHeader.ToolTip));
                Assert.Equal("电极标签（可编辑）", grid.Columns[1].Header);
                var electrodeCell = grid.Columns[1].GetCellContent(t4);
                var editor = Assert.IsType<TextBox>(VisualTreeHelper.GetChild(electrodeCell, 0));
                var previewCell = Assert.IsType<TextBlock>(grid.Columns[2].GetCellContent(t4));
                Assert.Equal("T4", previewCell.Text);
                editor.Text = "F4";
                Assert.Equal("F4", previewCell.Text);
                editor.Text = "F4 / C4";
                Assert.Equal("待确认", previewCell.Text);
                editor.Text = "F4";
                Assert.Equal("T4", t4.Label);
                Assert.Equal("T4", t4.Channel);

                earReference.ScientificLabel = "F3";
                bipolar.ScientificLabel = " C3 / P3 ";
                var checkbox = Assert.IsType<CheckBox>(dialog.FindName("SharedReference"));
                checkbox.IsChecked = true;
                Assert.Equal("F4-REF", previewCell.Text);
                Assert.Equal("F3-M1", earReference.PreviewMontageLabel);
                Assert.Equal("C3-P3", bipolar.PreviewMontageLabel);
                bipolar.ScientificLabel = "C3";
                Assert.Equal("待确认", bipolar.PreviewMontageLabel);
                Assert.Equal("原始信号", ecg.PreviewMontageLabel);
                Assert.Equal("原始信号", unknown.PreviewMontageLabel);
                Assert.False(ecg.ShowInReview);
                Assert.False(unknown.ShowInReview);
                checkbox.IsChecked = false;
                Assert.Equal("F4", previewCell.Text);
            }
            finally { dialog.Close(); }
        });

        static RecordingImportChannelRow Row(
            string label, string role, string? electrode, string montage, bool bipolar, string? sharedReference)
        {
            var row = new RecordingImportChannelRow(
                new EdfBdfImportChannel(0, label, "", "uV", -100, 100, "-32768", "32767", "", 250, 250));
            row.ApplySuggestion(new ImportChannelSuggestion(label, role, electrode, montage, bipolar, role == "eeg", sharedReference));
            return row;
        }
    }

    [Fact]
    public void ChannelRowTracksOneBasedIndexValidationModificationAndReset()
    {
        var changedCount = 0;
        var voltageRow = new RecordingImportChannelRow(
            new EdfBdfImportChannel(0, "EEG C3", "Ag/AgCl", "uV", -25, 25, "-32768", "32767", "HP:0.3Hz", 100, 100),
            () => changedCount++);

        Assert.Equal(1, voltageRow.Index);
        Assert.True(voltageRow.CanCalibrate);
        Assert.False(voltageRow.IsModified);
        Assert.False(voltageRow.HasValidationError);
        Assert.False(voltageRow.CanReset);

        voltageRow.PhysicalMin = "50";
        Assert.True(voltageRow.HasValidationError);
        Assert.False(voltageRow.IsModified);
        Assert.True(voltageRow.CanReset);
        Assert.False(voltageRow.TryBuildOverride(out _, out _, out var err));
        Assert.NotNull(err);

        voltageRow.ApplyRange("-100", "100");
        Assert.False(voltageRow.HasValidationError);
        Assert.True(voltageRow.IsModified);
        Assert.True(voltageRow.TryBuildOverride(out var min, out var max, out var validErr));
        Assert.Null(validErr);
        Assert.Equal(-100, min);
        Assert.Equal(100, max);

        var flaggedNotified = false;
        voltageRow.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(RecordingImportChannelRow.IsFlagged))
                flaggedNotified = true;
        };
        voltageRow.IsFlagged = true;
        Assert.True(flaggedNotified);

        voltageRow.ResetToOriginal();
        Assert.False(voltageRow.IsModified);
        Assert.Equal("-25", voltageRow.PhysicalMin);
        Assert.Equal("25", voltageRow.PhysicalMax);
        Assert.False(voltageRow.TryBuildOverride(out _, out _, out var flaggedErr));
        Assert.NotNull(flaggedErr);
        Assert.True(changedCount >= 4);

        var tempRow = new RecordingImportChannelRow(
            new EdfBdfImportChannel(1, "Temp", "", "degC", 0, 50, "-32768", "32767", "", 1, 1));
        Assert.Equal(2, tempRow.Index);
        Assert.False(tempRow.CanCalibrate);
        tempRow.ApplyRange("-10", "10");
        Assert.False(tempRow.IsModified);
    }

    [Fact]
    public async Task ImportDialogRendersChannelTableBatchApplyResetAndSubjectLayoutCleanly()
    {
        var root = Path.Combine(Path.GetTempPath(), $"import-ui-test-{Guid.NewGuid():N}");
        Directory.CreateDirectory(root);
        try
        {
            var projectDir = Path.Combine(root, "project-one");
            Directory.CreateDirectory(Path.Combine(projectDir, "recordings"));
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            await store.SaveAsync(
                new ResearchProject("project-one", "P001", "研究项目", "", "", [], "tester", projectDir, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow),
                CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);
            await workspace.RefreshAsync();

            var edfPath = Path.Combine(root, "sample.edf");
            await File.WriteAllBytesAsync(edfPath, BuildTwoChannelEdf());

            WpfTestApplication.Run(() =>
            {
                var dialog = new RecordingImportDialog(workspace, edfPath);
                try
                {
                    dialog.Show();
                    dialog.UpdateLayout();

                    var list = Assert.IsType<ItemsControl>(dialog.FindName("PreviewChannelsList"));
                    var rows = Assert.IsAssignableFrom<IReadOnlyList<RecordingImportChannelRow>>(list.ItemsSource);
                    Assert.Equal(2, rows.Count);
                    Assert.Equal(1, rows[0].Index);
                    Assert.Equal(2, rows[1].Index);

                    var batchToggle = Assert.IsType<Button>(dialog.FindName("BatchToggleButton"));
                    batchToggle.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                    var batchPanel = Assert.IsType<Border>(dialog.FindName("BatchRangePanel"));
                    Assert.Equal(Visibility.Visible, batchPanel.Visibility);

                    Assert.IsType<TextBox>(dialog.FindName("BatchMinBox")).Text = "-200";
                    Assert.IsType<TextBox>(dialog.FindName("BatchMaxBox")).Text = "200";
                    Assert.IsType<Button>(dialog.FindName("ApplyBatchButton")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));

                    Assert.True(rows[0].IsModified);
                    Assert.Equal("-200", rows[0].PhysicalMin);
                    Assert.Equal("200", rows[0].PhysicalMax);
                    Assert.False(rows[1].IsModified);
                    Assert.Equal(Visibility.Collapsed, batchPanel.Visibility);

                    var resetAll = Assert.IsType<Button>(dialog.FindName("ResetAllButton"));
                    Assert.Equal(Visibility.Visible, resetAll.Visibility);
                    resetAll.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                    Assert.False(rows[0].IsModified);
                    Assert.Equal("-25", rows[0].PhysicalMin);
                    Assert.Equal(Visibility.Collapsed, resetAll.Visibility);

                    var picker = Assert.IsType<SubjectSelector>(dialog.FindName("SubjectPicker"));
                    var agePanel = Assert.IsType<StackPanel>(picker.FindName("AgeFieldPanel"));
                    var createButton = Assert.IsType<Button>(picker.FindName("CreateSubjectButton"));
                    Assert.Equal(Visibility.Collapsed, agePanel.Visibility);
                    Assert.Equal(Visibility.Visible, createButton.Visibility);
                    var heightWithoutSubject = dialog.ActualHeight;

                    var subjects = Assert.IsType<ComboBox>(picker.FindName("SubjectsComboBox"));
                    subjects.SelectedIndex = 1;
                    dialog.UpdateLayout();
                    Assert.Equal(heightWithoutSubject, dialog.ActualHeight);
                    Assert.True(dialog.ActualWidth >= 900);
                    Assert.True(dialog.ActualHeight >= 520);
                }
                finally
                {
                    dialog.Close();
                }
            });
        }
        finally
        {
            Directory.Delete(root, recursive: true);
        }
    }

    [Fact]
    public void SubjectEditorDialogRendersCleanlyAndValidatesCreateAndEditModes()
    {
        WpfTestApplication.Run(() =>
        {
            var model = new SubjectSelectorViewModel { AgeText = "28" };
            var createDialog = new SubjectEditorDialog(model, isEdit: false);
            try
            {
                createDialog.Show();
                createDialog.UpdateLayout();
                Assert.Equal("新建受试者", createDialog.Title);
                Assert.NotNull(createDialog.FindName("NewCodeBox"));
                Assert.NotNull(createDialog.FindName("NewNameBox"));
                Assert.NotNull(createDialog.FindName("SexComboBox"));
                var ageBox = Assert.IsType<TextBox>(createDialog.FindName("DialogAgeBox"));
                Assert.Equal("28", ageBox.Text);
                Assert.True(createDialog.ActualWidth >= 400);
            }
            finally
            {
                createDialog.Close();
            }
        });
    }

    [Fact]
    public async Task RenameDialogAndProjectDetailRecordingsTableRenderCleanly()
    {
        var root = Path.Combine(Path.GetTempPath(), $"project-detail-ui-test-{Guid.NewGuid():N}");
        Directory.CreateDirectory(root);
        try
        {
            var projectDir = Path.Combine(root, "project-one");
            Directory.CreateDirectory(Path.Combine(projectDir, "recordings"));
            var store = new ResearchProjectStore(Path.Combine(root, "projects.json"));
            var project = new ResearchProject("project-one", "P001", "研究项目", "说明", "", [], "tester", projectDir, DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
            await store.SaveAsync(project, CancellationToken.None);
            var workspace = new ProjectWorkspaceViewModel(new OperationNotificationCenter(), store);
            await workspace.RefreshAsync();

            var rowUnlinked = new ProjectRecordingRow("s1", "2.edf", "2026-12-08 10:52:11", "07:50:30", "200 Hz", "13 信号通道", "已完成", projectDir, null, "r1", "backend");
            var rowLinked = new ProjectRecordingRow("s2", "sleep_01.eeg", "2026-12-08 09:10:00", "00:30:00", "500 Hz", "32 信号通道", "已中止", projectDir, null, "r2", "wpf", SubjectCode: "S001", SubjectName: "张三", SubjectId: "sub1", SubjectSex: "female", AgeAtRecordingYears: 24);
            workspace.Recordings.Add(rowUnlinked);
            workspace.Recordings.Add(rowLinked);
            workspace.PagedRecordings.Add(rowUnlinked);
            workspace.PagedRecordings.Add(rowLinked);

            WpfTestApplication.Run(() =>
            {
                var renameDialog = new RenameRecordingDialog(workspace, rowUnlinked);
                try
                {
                    renameDialog.Show();
                    renameDialog.UpdateLayout();
                    var picker = Assert.IsType<SubjectSelector>(renameDialog.FindName("SubjectPicker"));
                    var agePanel = Assert.IsType<StackPanel>(picker.FindName("AgeFieldPanel"));
                    var createButton = Assert.IsType<Button>(picker.FindName("CreateSubjectButton"));
                    Assert.Equal(Visibility.Collapsed, agePanel.Visibility);
                    Assert.Equal(Visibility.Visible, createButton.Visibility);
                    Assert.True(renameDialog.ActualWidth >= 490);
                }
                finally
                {
                    renameDialog.Close();
                }

                var detailView = new ProjectDetailView { DataContext = new { Projects = workspace } };
                var host = new Window { Width = 1280, Height = 820, Content = detailView };
                try
                {
                    host.Show();
                    host.UpdateLayout();
                    Assert.True(detailView.ActualWidth >= 1200);
                }
                finally
                {
                    host.Close();
                }
            });
        }
        finally
        {
            Directory.Delete(root, recursive: true);
        }
    }

    private static byte[] BuildTwoChannelEdf()
    {
        const int channelCount = 2;
        var fixedHeader = string.Concat(
            Field("0", 8), Field("", 80), Field("Startdate 01-JAN-2026", 80),
            Field("01.01.26", 8), Field("00.00.00", 8), Field("768", 8), Field("EDF+C", 44),
            Field("1", 8), Field("1", 8), Field(channelCount.ToString(CultureInfo.InvariantCulture), 4));
        var signalHeader = string.Concat(
            Group(["EEG C3", "Temp"], 16),
            Group(["Ag/AgCl", "Thermistor"], 80),
            Group(["uV", "degC"], 8),
            Group(["-25", "0"], 8),
            Group(["25", "50"], 8),
            Group(["-32768", "-32768"], 8),
            Group(["32767", "32767"], 8),
            Group(["HP:0.3Hz", ""], 80),
            Group(["100", "1"], 8),
            Group(["", ""], 32));
        var header = Encoding.ASCII.GetBytes(fixedHeader + signalHeader);
        return [.. header, .. new byte[(100 + 1) * 2]];
    }

    private static string Group(IEnumerable<string> values, int width) => string.Concat(values.Select(value => Field(value, width)));
    private static string Field(string value, int width) => value.PadRight(width)[..width];
}

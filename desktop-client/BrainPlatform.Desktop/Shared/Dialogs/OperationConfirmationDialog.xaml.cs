using System.Windows;

namespace BrainPlatform.Desktop.Shared.Dialogs;

/// <summary>Shared confirmation surface for destructive or session-ending actions.</summary>
public partial class OperationConfirmationDialog : Window
{
    public OperationConfirmationDialog(Window? owner, OperationConfirmationRequest request)
    {
        ArgumentNullException.ThrowIfNull(request);
        InitializeComponent();
        Owner = owner;
        DataContext = request;
    }

    public static bool Confirm(Window? owner, OperationConfirmationRequest request) =>
        new OperationConfirmationDialog(owner, request).ShowDialog() == true;

    private void OnConfirmClick(object sender, RoutedEventArgs e) => DialogResult = true;
}

public sealed record OperationConfirmationRequest(string TitleText, string MessageText, string ConfirmText)
{
    public static OperationConfirmationRequest RemoveProject(string projectName) => new(
        "确认移除项目",
        $"确定要从平台项目列表移除“{projectName}”吗？磁盘目录和已有原始数据不会删除。",
        "确认移除");

    public static OperationConfirmationRequest DeleteRecording(string recordingName) => new(
        "确认移入回收站",
        $"确定将数据记录“{recordingName}”移入当前项目的回收站吗？可随时查看、恢复或清空。",
        "移入回收站");

    public static OperationConfirmationRequest DeleteImportedRecording(string recordingName) => new(
        "确认移入回收站",
        $"确定将导入记录“{recordingName}”移入当前项目的回收站吗？原始文件会保留，可随时恢复。",
        "移入回收站");

    public static OperationConfirmationRequest PermanentlyDeleteTrashedRecording(string recordingName) => new(
        "确认彻底删除",
        $"确定彻底删除回收站中的“{recordingName}”吗？此操作不可恢复。若导入文件仍被其他项目或分析引用，系统会保留原始文件。",
        "彻底删除");

    public static OperationConfirmationRequest EmptyProjectTrash(string projectName, int count) => new(
        "确认清空回收站",
        $"确定清空项目“{projectName}”回收站中的全部 {count} 条记录吗？此操作不可恢复。",
        "清空回收站");

    public static OperationConfirmationRequest DeleteChannelConfiguration(string name) => new(
        "确认删除通道配置",
        $"确定要删除通道配置“{name}”吗？删除后不能用于新建导联或后续采集。",
        "确认删除");

    public static OperationConfirmationRequest DeleteMontageConfiguration(string name) => new(
        "确认删除导联配置",
        $"确定要删除导联配置“{name}”吗？删除后不能用于新建采集或回溯显示。",
        "确认删除");

    public static OperationConfirmationRequest DeleteEventDefinition(string name) => new(
        "确认删除事件",
        $"确定要删除事件“{name}”吗？已有历史记录引用的事件不能删除。",
        "确认删除");
}

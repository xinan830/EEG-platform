using System.Text.Json.Serialization;

namespace BrainPlatform.Desktop.Modules.Projects.Api;

public sealed record FileAnnotation(string Label, long Start, long Duration);
public sealed record ImportChannelHeader(string Label, string Unit);
public sealed record ImportChannelSuggestion(string Label, string Role, string? Electrode,
    [property: JsonPropertyName("raw_montage_label")] string RawMontageLabel,
    [property: JsonPropertyName("is_bipolar")] bool IsBipolar,
    [property: JsonPropertyName("show_in_review")] bool ShowInReview,
    [property: JsonPropertyName("shared_reference_montage_label")] string? SharedReferenceMontageLabel = null,
    [property: JsonPropertyName("mapping_label")] string? MappingLabel = null,
    [property: JsonPropertyName("positive_electrode")] string? PositiveElectrode = null,
    [property: JsonPropertyName("negative_electrode")] string? NegativeElectrode = null);

public sealed record SavedChannel(ImportChannelSuggestion Suggestion, string Unit, string Role, string? Name, bool Visible,
    string? Site = null, [property: JsonPropertyName("use_as_eog_proxy")] bool UseAsEogProxy = false);
public sealed record RecordingSettings(int Revision,
    [property: JsonPropertyName("source_sha256")] string SourceHash,
    [property: JsonPropertyName("declare_shared_reference")] bool SharedReference,
    SavedChannel[] Rows);
public sealed record ChannelSaveResult(bool Changed, [property: JsonPropertyName("scientific_change")] bool ScientificChange);

public interface IResearchProjectClient
{
    Task<RecordingSettings> GetChannelSettingsAsync(string id, CancellationToken token)
        => throw new NotSupportedException("当前项目服务不支持编辑通道。");
    Task<ChannelSaveResult> SaveChannelSettingsAsync(string id, RecordingSettings settings, CancellationToken token)
        => throw new NotSupportedException("当前项目服务不支持编辑通道。");
    Task<IReadOnlyList<ImportChannelSuggestion>> InspectImportChannelsAsync(
        IReadOnlyList<ImportChannelHeader> channels, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务无法识别导入通道。");
    Task<IReadOnlyList<FileAnnotation>> ReadFileAnnotationsAsync(string id, CancellationToken token)
        => throw new NotSupportedException("当前项目服务无法读取文件标注。");
    Task<System.Text.Json.JsonElement> ConvertContinuousAsync(string source, string destination, string unit, string layout, CancellationToken token)
        => throw new NotSupportedException("当前项目服务不支持 MAT 导入。");
    Task<BackendResearchProject> EnsureProjectAsync(string projectId, string name, string description, CancellationToken cancellationToken);
    Task<IReadOnlyList<BackendResearchProject>> ListProjectsAsync(CancellationToken cancellationToken)
        => Task.FromResult<IReadOnlyList<BackendResearchProject>>([]);
    Task<IReadOnlyList<BackendResearchSubject>> ListSubjectsAsync(string projectId, CancellationToken cancellationToken);
    Task<BackendResearchSubject> CreateSubjectAsync(string projectId, string localCode, CancellationToken cancellationToken);
    Task<SubjectResolutionResponse> ResolveSubjectAsync(string projectId, CreateSubjectRequest request, CancellationToken cancellationToken);
    Task<BackendResearchSubject> UpdateSubjectAsync(string projectId, string subjectId, CreateSubjectRequest request, CancellationToken cancellationToken);
    Task<SubjectDeletionResponse> DeleteSubjectAsync(string projectId, string subjectId, CancellationToken cancellationToken);
    Task<BackendResearchSession> BindSessionSubjectAsync(string projectId, string sessionId, BindResearchSessionRequest request, CancellationToken cancellationToken);
    Task<IReadOnlyList<BackendResearchSession>> ListSessionsAsync(string projectId, CancellationToken cancellationToken);
    Task<BackendResearchSession> CreateSessionAsync(string projectId, CreateResearchSessionRequest request, CancellationToken cancellationToken);
    Task<BackendResearchSession> RenameSessionAsync(string projectId, string sessionId, string name, CancellationToken cancellationToken);
    Task<BackendResearchSession> EditSessionAsync(string projectId, string sessionId, EditResearchSessionRequest request, CancellationToken cancellationToken);
    bool SupportsProjectTrash => false;
    Task<BackendProjectRecordingDeletion> DeleteImportedRecordingAsync(string projectId, string sessionId, CancellationToken cancellationToken);
    Task<BackendResearchSession> TrashSessionAsync(string projectId, string sessionId, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务不支持回收站。");
    Task<IReadOnlyList<BackendResearchSession>> ListTrashedSessionsAsync(string projectId, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务不支持回收站。");
    Task<BackendResearchSession> RestoreTrashedSessionAsync(string projectId, string sessionId, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务不支持回收站。");
    Task<BackendProjectRecordingDeletion> PurgeTrashedSessionAsync(string projectId, string sessionId, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务不支持回收站。");
    Task<BackendProjectTrashEmptyResponse> EmptyProjectTrashAsync(string projectId, CancellationToken cancellationToken)
        => throw new NotSupportedException("当前项目服务不支持回收站。");
    Task<BackendImportedRecording> ImportRecordingAsync(string projectId, string filePath, string? subjectId,
        string? newSubjectLocalCode, string? channelConfigurationSnapshotJson, IProgress<long>? progress,
        CancellationToken cancellationToken, string? newSubjectName = null, string? newSubjectSex = null,
        int? ageAtRecordingYears = null, string? physicalRangeOverridesJson = null);
    Task<BackendRecording> GetRecordingAsync(string recordingId, CancellationToken cancellationToken);
    Task<BackendRawSampleRange> ReadRawSamplesAsync(string recordingId, long startSample, long endSample,
        CancellationToken cancellationToken);
}

using System.Net.Http;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Net.Http.Headers;
using System.IO;

namespace BrainPlatform.Desktop.Modules.Projects.Api;

public sealed class HttpResearchProjectClient(HttpClient httpClient) : IResearchProjectClient
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);

    public Task<RecordingSettings> GetChannelSettingsAsync(string id, CancellationToken token) =>
        SendAsync<RecordingSettings>(HttpMethod.Get, $"api/recordings/{Escape(id)}/channel-settings", null, token);

    public Task<ChannelSaveResult> SaveChannelSettingsAsync(string id, RecordingSettings settings, CancellationToken token) =>
        SendAsync<ChannelSaveResult>(HttpMethod.Put, $"api/recordings/{Escape(id)}/channel-settings", new
        {
            settings.Revision, source_sha256 = settings.SourceHash, declare_shared_reference = settings.SharedReference,
            rows = settings.Rows.Select(r => new Dictionary<string, object?>
            {
                ["RawLabel"] = r.Suggestion.Label, ["ScientificLabel"] = r.Name, ["DisplayName"] = r.Name,
                ["Role"] = r.Role, ["ShowInReview"] = r.Visible, ["Site"] = r.Site,
                ["SecondaryUses"] = r.UseAsEogProxy ? new[] { PhysiologicalSecondaryUses.EogProxy } : Array.Empty<string>()
            })
        }, token);

    public async Task<IReadOnlyList<ImportChannelSuggestion>> InspectImportChannelsAsync(
        IReadOnlyList<ImportChannelHeader> channels, CancellationToken cancellationToken) =>
        await SendAsync<List<ImportChannelSuggestion>>(HttpMethod.Post, "api/recordings/import/channels",
            new { channels }, cancellationToken);

    public async Task<IReadOnlyList<FileAnnotation>> ReadFileAnnotationsAsync(string id, CancellationToken token) =>
        await SendAsync<List<FileAnnotation>>(HttpMethod.Get, $"api/recordings/{Escape(id)}/file-annotations", null, token);

    public async Task<JsonElement> ConvertContinuousAsync(string source, string destination, string unit, string layout, CancellationToken token)
    {
        await using var input = File.OpenRead(source);
        using var request = new HttpRequestMessage(HttpMethod.Post, $"api/recordings/continuous/convert?unit={Escape(unit)}&layout={Escape(layout)}")
        {
            Content = new StreamContent(input)
        };
        using var response = await httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token);
        if (!response.IsSuccessStatusCode) throw await CreateExceptionAsync(response, token);
        await using var output = File.Create(destination);
        await response.Content.CopyToAsync(output, token);
        return JsonSerializer.Deserialize<JsonElement>(response.Headers.GetValues("X-Conversion-Provenance").Single());
    }

    public Task<BackendResearchProject> EnsureProjectAsync(string projectId, string name, string description, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchProject>(HttpMethod.Put, $"api/projects/desktop/{Escape(projectId)}",
            new EnsureDesktopProjectRequest(name, description), cancellationToken);

    public async Task<IReadOnlyList<BackendResearchProject>> ListProjectsAsync(CancellationToken cancellationToken) =>
        await SendAsync<List<BackendResearchProject>>(HttpMethod.Get, "api/projects", null, cancellationToken)
            .ConfigureAwait(false);

    public async Task<IReadOnlyList<BackendResearchSubject>> ListSubjectsAsync(string projectId, CancellationToken cancellationToken) =>
        await SendAsync<List<BackendResearchSubject>>(HttpMethod.Get, $"api/projects/{Escape(projectId)}/subjects", null, cancellationToken)
            .ConfigureAwait(false);

    public Task<BackendResearchSubject> CreateSubjectAsync(string projectId, string localCode, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSubject>(HttpMethod.Post, $"api/projects/{Escape(projectId)}/subjects",
            new CreateSubjectRequest(localCode), cancellationToken);

    public async Task<IReadOnlyList<BackendResearchSession>> ListSessionsAsync(string projectId, CancellationToken cancellationToken) =>
        await SendAsync<List<BackendResearchSession>>(HttpMethod.Get, $"api/projects/{Escape(projectId)}/sessions", null, cancellationToken)
            .ConfigureAwait(false);

    public Task<SubjectResolutionResponse> ResolveSubjectAsync(string projectId, CreateSubjectRequest request, CancellationToken cancellationToken) =>
        SendAsync<SubjectResolutionResponse>(HttpMethod.Post, $"api/projects/{Escape(projectId)}/subjects/resolve", request, cancellationToken);

    public Task<BackendResearchSubject> UpdateSubjectAsync(string projectId, string subjectId, CreateSubjectRequest request, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSubject>(HttpMethod.Patch, $"api/projects/{Escape(projectId)}/subjects/{Escape(subjectId)}", request, cancellationToken);

    public Task<SubjectDeletionResponse> DeleteSubjectAsync(string projectId, string subjectId, CancellationToken cancellationToken) =>
        SendAsync<SubjectDeletionResponse>(HttpMethod.Delete, $"api/projects/{Escape(projectId)}/subjects/{Escape(subjectId)}", null, cancellationToken);

    public Task<BackendResearchSession> BindSessionSubjectAsync(string projectId, string sessionId, BindResearchSessionRequest request, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Patch, $"api/projects/{Escape(projectId)}/sessions/{Escape(sessionId)}", request, cancellationToken);

    public Task<BackendResearchSession> CreateSessionAsync(string projectId, CreateResearchSessionRequest request, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Post, $"api/projects/{Escape(projectId)}/sessions", request, cancellationToken);

    public bool SupportsProjectTrash => true;

    public Task<BackendProjectRecordingDeletion> DeleteImportedRecordingAsync(string projectId, string sessionId,
        CancellationToken cancellationToken) =>
        SendAsync<BackendProjectRecordingDeletion>(HttpMethod.Delete,
            $"api/projects/{Escape(projectId)}/sessions/{Escape(sessionId)}", null, cancellationToken);

    public Task<BackendResearchSession> TrashSessionAsync(string projectId, string sessionId,
        CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Post,
            $"api/projects/{Escape(projectId)}/sessions/{Escape(sessionId)}/trash", null, cancellationToken);

    public async Task<IReadOnlyList<BackendResearchSession>> ListTrashedSessionsAsync(string projectId,
        CancellationToken cancellationToken) =>
        await SendAsync<List<BackendResearchSession>>(HttpMethod.Get,
            $"api/projects/{Escape(projectId)}/trash/sessions", null, cancellationToken).ConfigureAwait(false);

    public Task<BackendResearchSession> RestoreTrashedSessionAsync(string projectId, string sessionId,
        CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Post,
            $"api/projects/{Escape(projectId)}/trash/sessions/{Escape(sessionId)}/restore", null, cancellationToken);

    public Task<BackendProjectRecordingDeletion> PurgeTrashedSessionAsync(string projectId, string sessionId,
        CancellationToken cancellationToken) =>
        SendAsync<BackendProjectRecordingDeletion>(HttpMethod.Delete,
            $"api/projects/{Escape(projectId)}/trash/sessions/{Escape(sessionId)}", null, cancellationToken);

    public Task<BackendProjectTrashEmptyResponse> EmptyProjectTrashAsync(string projectId,
        CancellationToken cancellationToken) =>
        SendAsync<BackendProjectTrashEmptyResponse>(HttpMethod.Post,
            $"api/projects/{Escape(projectId)}/trash/empty", null, cancellationToken);

    public Task<BackendResearchSession> RenameSessionAsync(string projectId, string sessionId, string name,
        CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Patch,
            $"api/projects/{Escape(projectId)}/sessions/{Escape(sessionId)}",
            new RenameResearchSessionRequest(name), cancellationToken);

    public async Task<BackendImportedRecording> ImportRecordingAsync(string projectId, string filePath, string? subjectId,
        string? newSubjectLocalCode, string? channelConfigurationSnapshotJson, IProgress<long>? progress,
        CancellationToken cancellationToken, string? newSubjectName = null, string? newSubjectSex = null,
        int? ageAtRecordingYears = null, string? physicalRangeOverridesJson = null)
    {
        using var file = new FileStream(filePath, FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 1024, FileOptions.Asynchronous | FileOptions.SequentialScan);
        using var content = new MultipartFormDataContent();
        var source = new ProgressStreamContent(file, file.Length, progress);
        source.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
        content.Add(source, "file", Path.GetFileName(filePath));
        if (subjectId is not null) content.Add(new StringContent(subjectId), "subject_id");
        if (newSubjectLocalCode is not null) content.Add(new StringContent(newSubjectLocalCode), "new_subject_local_code");
        if (newSubjectName is not null) content.Add(new StringContent(newSubjectName), "new_subject_name");
        if (newSubjectSex is not null) content.Add(new StringContent(newSubjectSex), "new_subject_sex");
        if (ageAtRecordingYears is not null)
            content.Add(new StringContent(ageAtRecordingYears.Value.ToString(System.Globalization.CultureInfo.InvariantCulture)), "age_at_recording_years");
        if (channelConfigurationSnapshotJson is not null)
            content.Add(new StringContent(channelConfigurationSnapshotJson), "channel_configuration_snapshot_json");
        if (physicalRangeOverridesJson is not null)
            content.Add(new StringContent(physicalRangeOverridesJson), "physical_range_overrides_json");
        var channelIdentity = await ReadExportChannelIdentityAsync(filePath, cancellationToken).ConfigureAwait(false);
        if (channelIdentity is not null)
            content.Add(new StringContent(channelIdentity), "export_channel_identity_json");
        using var request = new HttpRequestMessage(HttpMethod.Post, $"api/projects/{Escape(projectId)}/recordings/import") { Content = content };
        request.Headers.TryAddWithoutValidation("X-Request-ID", Guid.NewGuid().ToString("N"));
        using var response = await httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode) throw await CreateExceptionAsync(response, cancellationToken).ConfigureAwait(false);
        return await response.Content.ReadFromJsonAsync<BackendImportedRecording>(JsonOptions, cancellationToken).ConfigureAwait(false)
            ?? throw new ResearchProjectApiException(response.StatusCode, "EMPTY_RESPONSE", "项目服务返回了空响应。");
    }

    public Task<BackendResearchSession> EditSessionAsync(string projectId, string sessionId,
        EditResearchSessionRequest request, CancellationToken cancellationToken) =>
        SendAsync<BackendResearchSession>(HttpMethod.Patch,
            $"api/projects/{Escape(projectId)}/sessions/{Escape(sessionId)}", request, cancellationToken);

    private static async Task<string?> ReadExportChannelIdentityAsync(string filePath, CancellationToken cancellationToken)
    {
        var sidecarPath = filePath + ".labels.json";
        if (!File.Exists(sidecarPath)) return null;

        try
        {
            await using var sidecar = new FileStream(sidecarPath, FileMode.Open, FileAccess.Read, FileShare.Read,
                64 * 1024, FileOptions.Asynchronous | FileOptions.SequentialScan);
            var metadata = await JsonSerializer.DeserializeAsync<ExportChannelSidecar>(sidecar, JsonOptions, cancellationToken)
                .ConfigureAwait(false);
            var snapshot = metadata?.Hardware?.ChannelConfigurationSnapshot;
            if (metadata is null || string.IsNullOrWhiteSpace(metadata.ExportedSignalSha256) ||
                snapshot is not { ValueKind: JsonValueKind.Object } || metadata.Channels is not { Count: > 0 })
                throw new InvalidDataException("EDF/BDF 导出侧车缺少通道身份或配置快照。");

            return JsonSerializer.Serialize(new ExportChannelIdentity(
                metadata.ExportedSignalSha256,
                snapshot.Value,
                metadata.Channels,
                new ExportMontageSnapshots(
                    metadata.Hardware!.AcquisitionMontageSnapshotJson,
                    metadata.Hardware.MontageConfigurationSnapshotJson,
                    metadata.Hardware.MontageCatalogueSnapshotJson)));
        }
        catch (JsonException exception)
        {
            throw new InvalidDataException("EDF/BDF 导出侧车格式无效，无法安全恢复通道映射。", exception);
        }
    }

    public Task<BackendRecording> GetRecordingAsync(string recordingId, CancellationToken cancellationToken) =>
        SendAsync<BackendRecording>(HttpMethod.Get, $"api/recordings/{Escape(recordingId)}", null, cancellationToken);

    public async Task<BackendRawSampleRange> ReadRawSamplesAsync(string recordingId, long startSample, long endSample,
        CancellationToken cancellationToken)
    {
        const string media = "application/vnd.brain.raw-f64le-v1";
        using var request = new HttpRequestMessage(HttpMethod.Get,
            $"api/recordings/{Escape(recordingId)}/raw-samples?start_sample={startSample}&end_sample={endSample}");
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue(media));
        request.Headers.TryAddWithoutValidation("X-Request-ID", Guid.NewGuid().ToString("N"));
        using var response = await httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken)
            .ConfigureAwait(false);
        if (!response.IsSuccessStatusCode) throw await CreateExceptionAsync(response, cancellationToken).ConfigureAwait(false);
        if (response.Content.Headers.ContentType?.MediaType != media)
            throw new InvalidDataException("原始波形传输格式不匹配，请检查桌面端与服务端版本。");
        await using var stream = await response.Content.ReadAsStreamAsync(cancellationToken).ConfigureAwait(false);
        return await ReadSamplePacketAsync(stream, cancellationToken).ConfigureAwait(false);
    }

    internal static async Task<BackendRawSampleRange> ReadSamplePacketAsync(Stream stream, CancellationToken token)
    {
        var prefix = new byte[4];
        await stream.ReadExactlyAsync(prefix, token).ConfigureAwait(false);
        var size = System.Buffers.Binary.BinaryPrimitives.ReadInt32LittleEndian(prefix);
        if (size is <= 0 or > 16_777_216) throw new InvalidDataException("原始波形元数据长度无效。");
        var header = new byte[size];
        await stream.ReadExactlyAsync(header, token).ConfigureAwait(false);
        var block = JsonSerializer.Deserialize<BackendRawSampleRange>(header, JsonOptions);
        if (block is not { Channels.Count: > 0, ChannelUnits: not null, UnavailableIntervals: not null, ValuesVolts.Count: 0 }
            || block.StartSample < 0 || block.EndSample <= block.StartSample ||
            block.EndSample - block.StartSample > 500_000 / block.Channels.Count)
            throw new InvalidDataException("原始波形元数据无效。");
        var count = (int)(block.EndSample - block.StartSample);
        var width = block.Channels.Count;
        var data = new byte[count * width * sizeof(double)];
        await stream.ReadExactlyAsync(data, token).ConfigureAwait(false);
        if (await stream.ReadAsync(prefix, token).ConfigureAwait(false) != 0)
            throw new InvalidDataException("原始波形包含额外样本。");
        var rows = new double?[count][];
        for (int i = 0; i < count; i++)
        {
            rows[i] = new double?[width];
            for (int j = 0; j < width; j++)
            {
                var value = System.Buffers.Binary.BinaryPrimitives.ReadDoubleLittleEndian(
                    data.AsSpan((i * width + j) * sizeof(double)));
                rows[i][j] = double.IsFinite(value) ? value : null;
            }
        }
        return block with { ValuesVolts = rows };
    }

    private async Task<T> SendAsync<T>(HttpMethod method, string path, object? payload, CancellationToken cancellationToken)
    {
        using var request = new HttpRequestMessage(method, path);
        request.Headers.TryAddWithoutValidation("X-Request-ID", Guid.NewGuid().ToString("N"));
        if (payload is not null) request.Content = JsonContent.Create(payload, options: JsonOptions);
        using var response = await httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken)
            .ConfigureAwait(false);
        if (!response.IsSuccessStatusCode) throw await CreateExceptionAsync(response, cancellationToken).ConfigureAwait(false);
        return await response.Content.ReadFromJsonAsync<T>(JsonOptions, cancellationToken).ConfigureAwait(false)
            ?? throw new ResearchProjectApiException(response.StatusCode, "EMPTY_RESPONSE", "项目服务返回了空响应。");
    }

    private static async Task<ResearchProjectApiException> CreateExceptionAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        var code = response.StatusCode switch
        {
            HttpStatusCode.NotFound => "RESOURCE_NOT_FOUND",
            HttpStatusCode.Conflict => "RESOURCE_CONFLICT",
            HttpStatusCode.UnprocessableEntity => "REQUEST_INVALID",
            _ => "PROJECT_API_ERROR",
        };
        var message = $"项目服务请求失败（HTTP {(int)response.StatusCode}）。";
        JsonElement? details = null;
        try
        {
            using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync(cancellationToken).ConfigureAwait(false));
            if (document.RootElement.ValueKind == JsonValueKind.Object)
            {
                if (document.RootElement.TryGetProperty("code", out var errorCode) && errorCode.ValueKind == JsonValueKind.String)
                    code = errorCode.GetString() ?? code;
                if (document.RootElement.TryGetProperty("message", out var errorMessage) && errorMessage.ValueKind == JsonValueKind.String)
                    message = errorMessage.GetString() ?? message;
                if (document.RootElement.TryGetProperty("details", out var errorDetails) && errorDetails.ValueKind == JsonValueKind.Object)
                    details = errorDetails.Clone();
            }
        }
        catch (JsonException) { }
        return new ResearchProjectApiException(response.StatusCode, code, message, details);
    }

    private static string Escape(string value) =>
        string.IsNullOrWhiteSpace(value) ? throw new ArgumentException("资源 ID 不能为空。", nameof(value)) : Uri.EscapeDataString(value);

    private sealed record ExportChannelSidecar(
        [property: JsonPropertyName("exported_signal_sha256")] string? ExportedSignalSha256,
        [property: JsonPropertyName("hardware")] ExportHardwareMetadata? Hardware,
        [property: JsonPropertyName("channels")] IReadOnlyList<ExportChannelMapping>? Channels);

    private sealed record ExportHardwareMetadata(
        [property: JsonPropertyName("channel_configuration_snapshot_json")] JsonElement ChannelConfigurationSnapshot,
        [property: JsonPropertyName("acquisition_montage_snapshot_json")] JsonElement? AcquisitionMontageSnapshotJson,
        [property: JsonPropertyName("montage_configuration_snapshot_json")] JsonElement? MontageConfigurationSnapshotJson,
        [property: JsonPropertyName("montage_catalogue_snapshot_json")] JsonElement? MontageCatalogueSnapshotJson);

    private sealed record ExportChannelMapping(
        [property: JsonPropertyName("export_label")] string ExportLabel,
        [property: JsonPropertyName("source_label")] string SourceLabel,
        [property: JsonPropertyName("native_channel_index")] int? NativeChannelIndex,
        [property: JsonPropertyName("kind")] JsonElement Kind,
        [property: JsonPropertyName("physiological_identity")] JsonElement? PhysiologicalIdentity = null);

    private sealed record ExportChannelIdentity(
        [property: JsonPropertyName("exported_signal_sha256")] string ExportedSignalSha256,
        [property: JsonPropertyName("channel_configuration_snapshot_json")] JsonElement ChannelConfigurationSnapshot,
        [property: JsonPropertyName("channels")] IReadOnlyList<ExportChannelMapping> Channels,
        [property: JsonPropertyName("hardware")] ExportMontageSnapshots Hardware);

    private sealed record ExportMontageSnapshots(
        [property: JsonPropertyName("acquisition_montage_snapshot_json")] JsonElement? AcquisitionMontageSnapshotJson,
        [property: JsonPropertyName("montage_configuration_snapshot_json")] JsonElement? MontageConfigurationSnapshotJson,
        [property: JsonPropertyName("montage_catalogue_snapshot_json")] JsonElement? MontageCatalogueSnapshotJson);
}

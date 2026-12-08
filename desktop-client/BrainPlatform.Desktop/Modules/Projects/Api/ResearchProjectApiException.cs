using System.Net;
using System.Text.Json;

namespace BrainPlatform.Desktop.Modules.Projects.Api;

public sealed class ResearchProjectApiException(HttpStatusCode statusCode, string code, string message,
    JsonElement? details = null) : Exception(message)
{
    public HttpStatusCode StatusCode { get; } = statusCode;
    public string Code { get; } = code;
    public JsonElement? Details { get; } = details;
}

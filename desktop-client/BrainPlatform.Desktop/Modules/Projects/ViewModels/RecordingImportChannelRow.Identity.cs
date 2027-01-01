namespace BrainPlatform.Desktop.Modules.Projects.ViewModels;

public sealed partial class RecordingImportChannelRow
{
    private string site = "";
    private bool useAsEogProxy;

    public bool CanUseAsEogProxy => CanEditRole && role == PhysiologicalPrimaryTypes.Eeg;
    public bool CanSelectSite => CanEditRole && role is PhysiologicalPrimaryTypes.DedicatedEog or PhysiologicalPrimaryTypes.Emg;
    public IReadOnlyList<PhysiologicalIdentityOption> SiteOptions => SitesFor(role);
    internal bool AcceptsTemplateSite(string type, string value) =>
        value == "" || CanEditRole && SitesFor(type).Any(option => option.Value == value);
    private static IReadOnlyList<PhysiologicalIdentityOption> SitesFor(string role) => role switch
    {
        PhysiologicalPrimaryTypes.DedicatedEog => EyeSites,
        PhysiologicalPrimaryTypes.Emg => MuscleSites,
        _ => [],
    };
    private static readonly PhysiologicalIdentityOption[] EyeSites =
    [
        new("", "部位未指定"),
        new(PhysiologicalSites.LeftEye, "左眼"),
        new(PhysiologicalSites.RightEye, "右眼"),
    ];
    private static readonly PhysiologicalIdentityOption[] MuscleSites =
    [
        new("", "部位未指定"),
        new(PhysiologicalSites.Chin, "下颌"),
        new(PhysiologicalSites.LimbLeft, "左腿"),
        new(PhysiologicalSites.LimbRight, "右腿"),
    ];

    public string Site
    {
        get => site;
        set => SetProperty(ref site, value ?? "");
    }

    public bool UseAsEogProxy
    {
        get => useAsEogProxy;
        set => SetProperty(ref useAsEogProxy, CanUseAsEogProxy && value);
    }

    public string[] SecondaryUses => UseAsEogProxy ? [PhysiologicalSecondaryUses.EogProxy] : [];
}

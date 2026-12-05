namespace KarPurLauncher;

internal sealed record PerformancePresetSettings(
    string ShadowResolution,
    string AmbientOcclusion,
    string IndirectLight,
    string Population,
    string PeopleShown,
    string PeopleDetail,
    string PokemonDetail,
    string StutterReduction,
    string RunAhead);

internal static class PerformancePresets
{
    internal static readonly string[] Names = ["Balanced", "Performance", "Quality"];

    internal static PerformancePresetSettings Get(string name) => name switch
    {
        "Balanced" => new("0", "1", "1", "switch", "12", "2", "2", "aggressive", "0"),
        "Performance" => new("off", "0", "0", "switch", "12", "1", "1", "aggressive", "0"),
        "Quality" => new("3072", "3", "3", "enhanced", "24", "8", "6", "aggressive", "0"),
        _ => throw new ArgumentOutOfRangeException(nameof(name), name, "Unknown performance preset."),
    };
}

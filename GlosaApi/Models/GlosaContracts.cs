using System.Text.Json.Serialization;

namespace GlosaApi.Models;

public record GlosaRequest(
    string VehicleId,
    string TlsId,
    string LaneId,
    double DistanceToJunctionMeters,
    double CurrentSpeedMps,
    double MaxAllowedSpeedMps,
    int CurrentPhase,
    int PhaseElapsedSec,
    int LaneVehCount,
    int LaneHaltingCount,
    double LaneMeanSpeed,
    double LaneOccupancy,
    int CompetingVehCount,
    int CompetingHaltingCount,
    bool IsCurrentlyGreen,
    double? MinEcoSpeedMps = null,
    double? SafetyBufferSec = null,
    int? MaxLaneVehCount = null,
    bool? AllowAcceleration = null
);

public record GlosaResponse(
    string VehicleId,
    string TlsId,
    double PredictedTimeToGreenSec,
    double RecommendedSpeedMps,
    double RecommendedSpeedKmh,
    string AdvisoryAction
);

public class ModelMapping
{
    [JsonPropertyName("features")]
    public List<string> Features { get; set; } = [];

    [JsonPropertyName("tls_to_code")]
    public Dictionary<string, int> TlsToCode { get; set; } = [];

    [JsonPropertyName("lane_to_code")]
    public Dictionary<string, int> LaneToCode { get; set; } = [];
}

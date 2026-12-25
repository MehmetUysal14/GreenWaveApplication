using System.Text.Json.Serialization;

namespace GlosaApi.Models;

// TraCI'den veya simülasyondan gelen anlık araç + kavşak telemetrisi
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
    // --- YENİ: isteğe bağlı motor parametreleri (parametre taraması için) ---
    // Gönderilmezse (null) motorun varsayılan değerleri kullanılır.
    double? MinEcoSpeedMps = null,
    double? SafetyBufferSec = null,
    int? MaxLaneVehCount = null
);

// Ön yüze ve TraCI kapalı döngüsüne dönen hız önerisi yanıtı
public record GlosaResponse(
    string VehicleId,
    string TlsId,
    double PredictedTimeToGreenSec,
    double RecommendedSpeedMps,
    double RecommendedSpeedKmh,
    string AdvisoryAction // "MAINTAIN", "DECELERATE_GLIDE", "STOP_REQUIRED", "CRUISE_GREEN"
);

// Python tarafında üretilen model_mapping.json şeması
public class ModelMapping
{
    [JsonPropertyName("features")]
    public List<string> Features { get; set; } = [];

    [JsonPropertyName("tls_to_code")]
    public Dictionary<string, int> TlsToCode { get; set; } = [];

    [JsonPropertyName("lane_to_code")]
    public Dictionary<string, int> LaneToCode { get; set; } = [];
}

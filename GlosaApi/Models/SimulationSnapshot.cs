namespace GlosaApi.Models;

public record VehicleTelemetryDto(
    string VehicleId,
    double Lat,
    double Lon,
    double CurrentSpeedKmh,
    double? RecommendedSpeedKmh,
    string? AdvisoryAction,
    string? TargetTlsId,
    double? PredictedTtgSec,
    double? DistanceToTlsM = null,
    string? TargetLightState = null
);

public record TrafficLightStateDto(
    string TlsId,
    double Lat,
    double Lon,
    int CurrentPhase,
    string RygState
);

public record SimulationSnapshot(
    double SimTime,
    bool GlosaEnabled,
    List<VehicleTelemetryDto> Vehicles,
    List<TrafficLightStateDto> TrafficLights,
    DateTime UpdatedAtUtc
);
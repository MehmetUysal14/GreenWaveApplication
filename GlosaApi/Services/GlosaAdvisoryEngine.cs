using GlosaApi.Models;

namespace GlosaApi.Services;

public class GlosaAdvisoryEngine
{
    private const double MinEcoSpeedMps = 9.72;
    private const double SafetyBufferSec = 0.5;
    private const int DefaultMaxLaneVehCount = 2;
    private const double AvgVehicleSlotMeters = 7.5;

    public GlosaResponse CalculateAdvisory(GlosaRequest req, double predictedTtg)
    {
        double maxSpeed = req.MaxAllowedSpeedMps > 0 ? req.MaxAllowedSpeedMps : 13.89;

        double minEco = req.MinEcoSpeedMps ?? MinEcoSpeedMps;
        double buffer = req.SafetyBufferSec ?? SafetyBufferSec;
        int maxVeh = req.MaxLaneVehCount ?? DefaultMaxLaneVehCount;
        bool allowAccel = req.AllowAcceleration ?? true;

        if (req.LaneHaltingCount >= 1 || req.LaneVehCount > maxVeh)
        {
            return BuildResponse(req, predictedTtg, maxSpeed, "STOP_REQUIRED");
        }

        if (req.IsCurrentlyGreen || predictedTtg <= 0.5)
        {
            return BuildResponse(req, 0.0, maxSpeed, "CRUISE_GREEN");
        }

        double effectiveDist = Math.Max(10.0, req.DistanceToJunctionMeters - (req.LaneHaltingCount * AvgVehicleSlotMeters));
        double targetSpeedMps = effectiveDist / (predictedTtg + buffer);

        if (targetSpeedMps >= maxSpeed)
        {
            return BuildResponse(req, predictedTtg, maxSpeed, "MAINTAIN");
        }

        if (!allowAccel && targetSpeedMps >= req.CurrentSpeedMps)
        {
            return BuildResponse(req, predictedTtg, req.CurrentSpeedMps, "MAINTAIN");
        }

        if (targetSpeedMps >= minEco)
        {
            return BuildResponse(req, predictedTtg, targetSpeedMps, "DECELERATE_GLIDE");
        }

        return BuildResponse(req, predictedTtg, 0.0, "STOP_REQUIRED");
    }

    private static GlosaResponse BuildResponse(GlosaRequest req, double ttg, double speedMps, string action)
    {
        double clampedSpeed = Math.Round(Math.Clamp(speedMps, 0.0, req.MaxAllowedSpeedMps), 2);
        return new GlosaResponse(
            VehicleId: req.VehicleId,
            TlsId: req.TlsId,
            PredictedTimeToGreenSec: ttg,
            RecommendedSpeedMps: clampedSpeed,
            RecommendedSpeedKmh: Math.Round(clampedSpeed * 3.6, 1),
            AdvisoryAction: action
        );
    }
}

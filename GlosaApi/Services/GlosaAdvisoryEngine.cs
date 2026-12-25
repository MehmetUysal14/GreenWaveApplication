using GlosaApi.Models;

namespace GlosaApi.Services;

public class GlosaAdvisoryEngine
{
    private const double MinEcoSpeedMps = 9.72; // 35 km/h: Arkadaki trafiği kilitlemeyen ve actuated gap-out tetiklemeyen alt sınır
    private const double SafetyBufferSec = 0.5; // LightGBM (0.90s MAE) için minimal tampon
    private const int DefaultMaxLaneVehCount = 2; // YENİ: şeritte bundan fazla araç varsa öneri verme
    private const double AvgVehicleSlotMeters = 7.5;

    public GlosaResponse CalculateAdvisory(GlosaRequest req, double predictedTtg)
    {
        double maxSpeed = req.MaxAllowedSpeedMps > 0 ? req.MaxAllowedSpeedMps : 13.89;

        // YENİ: istekte değer varsa onu, yoksa varsayılanı kullan
        double minEco = req.MinEcoSpeedMps ?? MinEcoSpeedMps;
        double buffer = req.SafetyBufferSec ?? SafetyBufferSec;
        int maxVeh = req.MaxLaneVehCount ?? DefaultMaxLaneVehCount;

        // 1. Şeritte kuyruk varsa veya arkada takipçi araç birikmişse trafiği yavaşlatma
        if (req.LaneHaltingCount >= 1 || req.LaneVehCount > maxVeh) // DEĞİŞTİ: 2 -> maxVeh
        {
            return BuildResponse(req, predictedTtg, maxSpeed, "STOP_REQUIRED");
        }

        // 2. Işık yeşilse veya 0.5 sn içinde yeşile dönecekse hızını koru
        if (req.IsCurrentlyGreen || predictedTtg <= 0.5)
        {
            return BuildResponse(req, 0.0, maxSpeed, "CRUISE_GREEN");
        }

        double effectiveDist = Math.Max(10.0, req.DistanceToJunctionMeters - (req.LaneHaltingCount * AvgVehicleSlotMeters));
        double targetSpeedMps = effectiveDist / (predictedTtg + buffer); // DEĞİŞTİ: SafetyBufferSec -> buffer

        // 3. Mevcut limit hızla zaten yeşil yandıktan sonra varacaksa hızını koru
        if (targetSpeedMps >= maxSpeed)
        {
            return BuildResponse(req, predictedTtg, maxSpeed, "MAINTAIN");
        }

        // 4. Sadece 35-50 km/h aralığında yumuşak süzülme mümkünse öner
        if (targetSpeedMps >= minEco) // DEĞİŞTİ: MinEcoSpeedMps -> minEco
        {
            return BuildResponse(req, predictedTtg, targetSpeedMps, "DECELERATE_GLIDE");
        }

        // 5. Çok erken varıyorsa (35 km/h altı gerekiyorsa) yavaşlatıp arkayı tıkama, normal akışa bırak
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

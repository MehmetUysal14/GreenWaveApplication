using System.Text.Json;
using GlosaApi.Models;
using Microsoft.ML.OnnxRuntime;
using Microsoft.ML.OnnxRuntime.Tensors;

namespace GlosaApi.Services;

public class SpatInferenceService : IDisposable
{
    private readonly InferenceSession _session;
    private readonly ModelMapping _mapping;
    private readonly string _inputName;

    public SpatInferenceService(IWebHostEnvironment env)
    {
        var modelPath = Path.Combine(env.ContentRootPath, "spat_lgbm_model.onnx");
        var mappingPath = Path.Combine(env.ContentRootPath, "model_mapping.json");

        var jsonText = File.ReadAllText(mappingPath);
        _mapping = JsonSerializer.Deserialize<ModelMapping>(jsonText)
                   ?? throw new InvalidOperationException("model_mapping.json okunamadı.");

        _session = new InferenceSession(modelPath);
        _inputName = _session.InputMetadata.Keys.First();
    }

    public double PredictTimeToGreen(GlosaRequest req)
    {
        if (req.IsCurrentlyGreen)
            return 0.0;

        // Bilinmeyen ID gelirse -1.0 (LightGBM/pandas missing code davranışı)
        float tlsCode = _mapping.TlsToCode.TryGetValue(req.TlsId, out var tCode) ? tCode : -1f;
        float laneCode = _mapping.LaneToCode.TryGetValue(req.LaneId, out var lCode) ? lCode : -1f;

        // Sıralama train_model.py içindeki feature_cols ile birebir aynı olmalıdır
        float[] inputData =
        [
            tlsCode,
            laneCode,
            req.CurrentPhase,
            req.PhaseElapsedSec,
            req.LaneVehCount,
            req.LaneHaltingCount,
            (float)req.LaneMeanSpeed,
            (float)req.LaneOccupancy,
            req.CompetingVehCount,
            req.CompetingHaltingCount
        ];

        var tensor = new DenseTensor<float>(inputData, [1, 10]);
        var inputs = new List<NamedOnnxValue>
        {
            NamedOnnxValue.CreateFromTensor(_inputName, tensor)
        };

        using var results = _session.Run(inputs);
        var predictedSeconds = results.First().AsEnumerable<float>().First();

        // Negatif tahminleri 0'a sabitle
        return Math.Max(0.0, Math.Round(predictedSeconds, 2));
    }

    public void Dispose() => _session.Dispose();
}
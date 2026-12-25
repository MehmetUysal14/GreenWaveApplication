using GlosaApi.Models;

namespace GlosaApi.Services;

public class SimulationStateProvider
{
    private readonly object _lock = new();
    private SimulationSnapshot _latestSnapshot = new(
        SimTime: 0,
        GlosaEnabled: false,
        Vehicles: [],
        TrafficLights: [],
        UpdatedAtUtc: DateTime.UtcNow
    );

    public void UpdateSnapshot(SimulationSnapshot snapshot)
    {
        lock (_lock)
        {
            _latestSnapshot = snapshot;
        }
    }

    public SimulationSnapshot GetLatestSnapshot()
    {
        lock (_lock)
        {
            return _latestSnapshot;
        }
    }
}
using GlosaApi.Models;
using GlosaApi.Services;

var builder = WebApplication.CreateBuilder(args);

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen();

builder.Services.AddSingleton<SpatInferenceService>();
builder.Services.AddSingleton<GlosaAdvisoryEngine>();
builder.Services.AddSingleton<SimulationStateProvider>();

builder.Services.AddCors(options =>
{
    options.AddDefaultPolicy(policy => policy.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod());
});

var app = builder.Build();
app.UseCors();
app.UseStaticFiles(); // wwwroot/index.html harita arayüzünü sunar

app.UseSwagger();
app.UseSwaggerUI();

app.MapGet("/api/health", () => Results.Ok(new { Status = "Active", Model = "spat_lgbm_model.onnx" }));

app.MapPost("/api/glosa/advise", (
    GlosaRequest request,
    SpatInferenceService spatService,
    GlosaAdvisoryEngine glosaEngine) =>
{
    double predictedTtg = spatService.PredictTimeToGreen(request);
    return Results.Ok(glosaEngine.CalculateAdvisory(request, predictedTtg));
});

app.MapPost("/api/glosa/advise-batch", (
    List<GlosaRequest> requests,
    SpatInferenceService spatService,
    GlosaAdvisoryEngine glosaEngine) =>
{
    var responses = requests.Select(req =>
    {
        double predictedTtg = spatService.PredictTimeToGreen(req);
        return glosaEngine.CalculateAdvisory(req, predictedTtg);
    });
    return Results.Ok(responses);
});

// TraCI'nin her adımda anlık harita/araç verisini ittiği uç nokta
app.MapPost("/api/simulation/state", (SimulationSnapshot snapshot, SimulationStateProvider stateProvider) =>
{
    stateProvider.UpdateSnapshot(snapshot);
    return Results.Ok();
});

// Harita ön yüzünün (index.html) canlı veriyi okuduğu uç nokta
app.MapGet("/api/simulation/state", (SimulationStateProvider stateProvider) =>
{
    return Results.Ok(stateProvider.GetLatestSnapshot());
});

app.Run("http://localhost:5050");
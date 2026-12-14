param([Parameter(Mandatory=$true)][string]$JobFile)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$job = Get-Content -LiteralPath $JobFile -Encoding UTF8 -Raw | ConvertFrom-Json
$halconRootPath = [string]$job.halcon_root
$env:PATH = (Join-Path $halconRootPath 'bin\x64-win64') + ';' + $env:PATH
$assemblyPath = Join-Path $halconRootPath 'bin\dotnet35\halcondotnet.dll'
Add-Type -Path $assemblyPath
Add-Type -ReferencedAssemblies $assemblyPath -TypeDefinition @'
using System;
using System.Collections.Generic;
using HalconDotNet;

public class HalconCandidate {
    public double Score;
    public double[] Pose;
    public double[] HomMat3d;
    public bool InvertedModelNormals;
}
public static class HalconSurfaceWorker {
    public static string Version() {
        HTuple version;
        HOperatorSet.GetSystem("version", out version);
        return version.S;
    }
    public static HalconCandidate[] Match(string modelPath, string scenePath,
        double sampleDistance, double relativeDistance, double keyFraction,
        double minScore, int numMatches, double scoringDistance, double refinementDistance) {
        HTuple model = new HTuple(), scene = new HTuple();
        HTuple sampledModel = new HTuple(), sampledScene = new HTuple();
        var results = new List<HalconCandidate>();
        try {
            HOperatorSet.SetSystem("seed_rand", 42);
            HTuple status;
            HOperatorSet.ReadObjectModel3d(modelPath, "m", new HTuple(), new HTuple(), out model, out status);
            HOperatorSet.ReadObjectModel3d(scenePath, "m", new HTuple(), new HTuple(), out scene, out status);
            // Recompute compatible normals in HALCON; original PLY files remain untouched.
            HOperatorSet.SampleObjectModel3d(model, "fast_compute_normals", sampleDistance,
                new HTuple(), new HTuple(), out sampledModel);
            HOperatorSet.SampleObjectModel3d(scene, "fast_compute_normals", sampleDistance,
                new HTuple(), new HTuple(), out sampledScene);
            foreach (bool invert in new bool[] {false, true}) {
                HTuple surface = new HTuple();
                try {
                    HOperatorSet.CreateSurfaceModel(sampledModel, relativeDistance,
                        "model_invert_normals", invert ? "true" : "false", out surface);
                    HTuple pose, score, resultHandle;
                    HTuple names = new HTuple(new string[] {"num_matches", "dense_pose_refinement", "pose_ref_num_steps",
                        "pose_ref_scoring_dist_abs", "pose_ref_dist_threshold_abs"});
                    HTuple values = new HTuple(numMatches).TupleConcat("true").TupleConcat(30)
                        .TupleConcat(scoringDistance).TupleConcat(refinementDistance);
                    HOperatorSet.FindSurfaceModel(surface, sampledScene, relativeDistance,
                        keyFraction, minScore, "false", names, values,
                        out pose, out score, out resultHandle);
                    for (int i = 0; i < score.Length; ++i) {
                        HTuple onePose = pose.TupleSelectRange(i*7, i*7+6);
                        HTuple hom;
                        HOperatorSet.PoseToHomMat3d(onePose, out hom);
                        results.Add(new HalconCandidate {
                            Score = score[i].D, Pose = onePose.TupleReal().ToDArr(), HomMat3d = hom.TupleReal().ToDArr(),
                            InvertedModelNormals = invert
                        });
                    }
                } finally {
                    if (surface.Length > 0) HOperatorSet.ClearSurfaceModel(surface);
                }
            }
            return results.ToArray();
        } finally {
            foreach (HTuple handle in new HTuple[] {sampledModel, sampledScene, model, scene})
                if (handle.Length > 0) HOperatorSet.ClearObjectModel3d(handle);
        }
    }
}
'@
$batchResults = @()
foreach ($item in $job.items) {
    Write-Output ('HALCON matching: ' + $item.name)
    try {
        $matches = [HalconSurfaceWorker]::Match([string]$item.template, [string]$item.scene,
            [double]$job.sample_distance_m, [double]$job.relative_distance,
            [double]$job.key_fraction, [double]$job.min_score, [int]$job.num_matches,
            [double]$job.scoring_distance_m, [double]$job.refinement_distance_m)
        $batchResults += [PSCustomObject]@{name=$item.name; candidates=@($matches); error=$null}
        Write-Output ('Candidates: ' + $matches.Count)
    } catch {
        $batchResults += [PSCustomObject]@{name=$item.name; candidates=@(); error=$_.Exception.ToString()}
        Write-Output ('HALCON failed: ' + $_.Exception.Message)
    }
}
$result = [PSCustomObject]@{halcon_version=[HalconSurfaceWorker]::Version(); items=@($batchResults)}
$result | ConvertTo-Json -Depth 15 | Set-Content -LiteralPath $job.result_path -Encoding UTF8

using System;
using System.IO;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;

public static class ExportFixture
{
    public static void Run()
    {
        if (EditorUserBuildSettings.activeBuildTarget != BuildTarget.iOS)
            throw new InvalidOperationException("Expected iOS active build target");
        EditorSceneManager.NewScene(NewSceneSetup.EmptyScene);
        var camera = new GameObject("Camera").AddComponent<Camera>();
        camera.transform.position = new Vector3(0, 0, -5);
        var cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
        cube.AddComponent<FixtureControl>();
        const string scene = "Assets/Fixture.unity";
        EditorSceneManager.SaveScene(cube.scene, scene);
        PlayerSettings.SetApplicationIdentifier(NamedBuildTarget.iOS, "org.example.r60d.fixture");
        PlayerSettings.SetScriptingBackend(NamedBuildTarget.iOS, ScriptingImplementation.IL2CPP);
        PlayerSettings.SetArchitecture(NamedBuildTarget.iOS, 1);
        Directory.CreateDirectory("Bundle");
        if (BuildPipeline.BuildAssetBundles("Bundle", new[] {
            new AssetBundleBuild { assetBundleName = "fixture-scene", assetNames = new[] { scene } }
        }, BuildAssetBundleOptions.StrictMode, BuildTarget.iOS) == null)
            throw new InvalidOperationException("Original iOS bundle failed");
        var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions {
            scenes = new[] { scene }, target = BuildTarget.iOS, locationPathName = "Export",
            options = BuildOptions.StrictMode
        });
        if (report.summary.result != BuildResult.Succeeded)
            throw new InvalidOperationException("Original iOS player export failed");
        Debug.Log("R60D_IOS_IL2CPP_EXPORT_PASS");
    }
}

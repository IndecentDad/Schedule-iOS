using UnityEngine;

public sealed class FixtureControl : MonoBehaviour
{
    public int Seed = 41;

    private void Awake()
    {
        Debug.Log("R60D_ORIGINAL_SCENE " + (Seed + 1));
    }
}

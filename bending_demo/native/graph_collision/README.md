# Graph collision kernel

Local C++ translation of the existing `planner.py` and `collision.py` segment
predicates. It is used only by the adaptive graph's segment queries. Finished
pipe/network validation remains in the shared Python geometry code.

The supplied Windows x64 DLL is byte-identical to the artifact validated in
`benchmark_runs/native_graph_collision_20261020` and the accepted combined
confirmation in `benchmark_runs/layout_cost_order_20261021/confirmation`.
Source, DLL hash and compiler flags are recorded in `sources.lock.json`.

The arithmetic matches CPython 3.12 compensated float summation. The binding
uses the original Python predicates if this runtime or DLL is unavailable.
Environment arrays belong to one graph and are rebuilt for changed geometry.

Build from the program directory with MSVC/CMake:

```powershell
cmake -S native/graph_collision -B native/graph_collision-build -A x64
cmake --build native/graph_collision-build --config Release
```

The output is `native/graph_collision-build/Release/graph_collision.dll`.
Rebuilt binaries must pass numerical/tangency equivalence and the complete
product regression before replacing `native/bin/graph_collision.dll`; update
the source lock and runtime build identity as part of that release.

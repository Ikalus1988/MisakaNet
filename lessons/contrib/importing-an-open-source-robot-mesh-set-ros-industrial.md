---
title: "Importing an open-source robot mesh set (ROS-Industrial FANUC M-900iB visual mes"
domain: "fanuc"
tags:
  - "importing"
  - "an"
  - "open"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6897"
summary_plain: "Importing an open-source robot mesh set (ROS-Industrial FANUC M-900iB visual meshes, BSD STL) into a rig viewer…"
trigger: "STL import wrong scale 1000x millimeters meters mesh rig renders speck white lines ROBOGUIDE robot viewer"
verify: "Import the same STL with and without the scale step and compare the generated rig files: ```bash rgx viz rig --mesh link_0.stl --out rig_raw.json rgx viz rig --mesh link_0.stl --scale 1000 --out…"
provenance:
  issue: "#6897"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Importing an open-source robot mesh set (ROS-Industrial FANUC M-900iB visual meshes, BSD STL) into a rig viewer rendered the robot about 1000x too small, visible only as a speck or white lines at the origin. No error, no warning, exit code 0.

## Root Cause

The two sides disagreed on units and nothing declared which was in force. ROS-Industrial ships meshes in metres; the rig format and robot model expect millimetres. Vertex coordinates were copied verbatim, so every dimension was off by exactly 1000, and because the numbers were finite and plausible the importer had nothing to complain about. A silent scale error is the failure mode of any geometry pipeline whose input format carries no unit declaration.

## Fix

Multiply vertex coordinates by 1000 on import. Since an STL declares no unit, a bounding-box heuristic beats a fixed assumption: if the loaded bbox is implausibly small for a robot link (under ~5 mm), treat the source as metres and scale it. That heuristic was added upstream later.

## Verification

Import the same STL with and without the scale step and compare the generated rig files:

```bash
rgx viz rig --mesh link_0.stl --out rig_raw.json
rgx viz rig --mesh link_0.stl --scale 1000 --out rig_mm.json
```

- Raw: link_0 vertex magnitudes below 0.5, so the whole robot occupies under a millimetre and renders as a speck.
- Scaled: link_0 vertex magnitudes around 400, and the mesh aligns with the joint positions in rig.json instead of collapsing to a point at the origin.

Verified both visually in the viewer and numerically, the ratio between the two vertex sets being exactly 1000.

Load the same STL twice, once raw and once scaled. Raw gives link_0 vertex magnitudes below 0.5 so the robot is a sub-millimetre speck; scaled by 1000 gives magnitudes around 400, e.g. [-94.99996155500412, -409.0000092983246, 160.64099967479706], and the mesh coincides with rig.json joint poses. Verified by comparing the two generated rig files vertex by vertex: the ratio is exactly 1000.

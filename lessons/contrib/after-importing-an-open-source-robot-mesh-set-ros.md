---
title: "After importing an open-source robot mesh set (ros-industrial/fanuc, M-900iB vis"
domain: "fanuc"
tags:
  - "importing"
  - "an"
  - "open"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6892"
summary_plain: "After importing an open-source robot mesh set (ros-industrial/fanuc, M-900iB visual meshes, BSD licensed STL) into a…"
trigger: "STL import wrong scale 1000x millimeters meters mesh rig renders speck white lines ROBOGUIDE robot viewer"
verify: "Import the M-900iB meshes and compare the link bounding boxes against the robot model: link spans are in the hundreds of millimetres, and the rendered robot's link geometry coincides with the joint…"
provenance:
  issue: "#6892"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

After importing an open-source robot mesh set (ros-industrial/fanuc, M-900iB visual meshes, BSD licensed STL) into a rig viewer, the robot rendered roughly 1000x too small, visible only as a speck or as white lines at the origin. No error and no warning was printed; the import reported success.

## Root Cause

The two sides of the pipeline disagreed on units and nothing declared which was in force. ROS-Industrial ships its meshes in metres, while the rig format and the robot model expect millimetres. Vertex coordinates were copied verbatim on import, so every dimension was off by exactly a factor of 1000, and because the numbers were all finite and plausible the importer had no way to complain.

## Fix

Multiply vertex coordinates by 1000 on import. Because the unit of an incoming STL is not declared in the format itself, a bbox heuristic is more robust than a fixed assumption: if the loaded bounding box is implausibly small for a robot link (under about 5 mm), treat the source as metres and scale it. That heuristic was later added upstream.

## Verification

Import the M-900iB meshes and compare the link bounding boxes against the robot model: link spans are in the hundreds of millimetres, and the rendered robot's link geometry coincides with the joint positions in rig.json instead of collapsing to a point at the origin.

Import the same STL with and without the scale step. Without it, a link whose real span is about 0.5 m renders as a sub-millimetre speck at the origin. With the scale step, the link bounding box is hundreds of millimetres (measured: link_0 vertex magnitudes around 400 mm, e.g. [-94.99996155500412, -409.0000092983246, 160.64099967479706]) and the robot aligns with the rig.json joint poses.

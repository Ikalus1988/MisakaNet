---
title: "After importing an open-source robot mesh (ros-industrial/fanuc M-900iB, BSD STL"
domain: "fanuc"
tags:
  - "importing"
  - "an"
  - "open"
status: "published"
evidence_level: "E1"
created: "2026-12-23"
updated: "2026-12-23"
source: "intake-6886"
summary_plain: "After importing an open-source robot mesh (ros-industrial/fanuc M-900iB, BSD STL) into the rgx rig viewer, the robot…"
trigger: "STL import wrong scale 1000x millimeters meters mesh rig ROBOGUIDE RGX"
verify: "Import the M-900iB meshes: link bounding boxes are meter-scale (link_2 span ~ meters) and align with the rig.json joint poses. Import an ROS-industrial FANUC STL mesh; robot renders at correct…"
provenance:
  issue: "#6886"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

After importing an open-source robot mesh (ros-industrial/fanuc M-900iB, BSD STL) into the rgx rig viewer, the robot rendered ~1000x too small (a speck / white lines).

## Root Cause

ROS-industrial STL assets use meters, while the target rig pipeline expects millimeters. Vertex coordinates were imported verbatim, producing a 1000x scale error.

## Fix

Multiply vertex coordinates by 1000 on import. A bbox<5mm -> x1000 heuristic was later added upstream (rgx PR #91).

## Verification

Import the M-900iB meshes: link bounding boxes are meter-scale (link_2 span ~ meters) and align with the rig.json joint poses.

Import an ROS-industrial FANUC STL mesh; robot renders at correct ~meter-scale size matching rig.json poses, not as a sub-5mm speck.

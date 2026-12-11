# 🧬 BioMass Calculator for Blender

**BioMass Calculator** is a lightweight, non-destructive topological volume, mass, morphometric, and biomechanical analysis addon designed for Blender 4.0–5.1. It allows paleontologists, 3D artists, and modelers to divide complex creatures into virtual segments, measure spine lengths and wingspans, compute precise volumes ($m^3$) and masses ($kg$), and inspect Center of Mass, inertia ellipsoids, and ground load distribution in real time without altering base geometry.

---

## 🌟 Key Features

*   **Non-Destructive Segmentation:** Split models into virtual compartments using edge-loop partitions without altering underlying geometry.
*   **Virtual Curves & Measurements:** Measure spine length, wingspan, and other morphometric parameters using smart snap modes (Center, Volume, Surface).
*   **Precise Volume & Mass Engine:** Compute accurate volumes ($m^3$) and masses ($kg$) based on custom material densities ($kg/m^3$) for each segment.
*   **Center of Mass & Inertia Ellipsoid:** Visualize the model's exact 3D Center of Mass with a vertical ground projection line and an equivalent inertia ellipsoid in the viewport.
*   **Ground Contact & Load Distribution:** Automatically detects surface contact areas, checks posture stability, and calculates weight distribution across limbs, tail, or resting surfaces.
*   **Rig & Pose Mode Support:** Boundaries, segments, and curves deform dynamically with armature rigs, with automatic Rest Position switching during editing.
*   **Adaptive Scientific Units & API:** Automatically formats UI values across scales (from mg/mm³ to Mt/km³) while exposing raw SI metrics via `obj.biomass_settings` for external scripts and databases.

---

## 🚀 Installation

Download the latest release `.zip` from [Releases](https://github.com/Quazzy23/biomass-calculator/releases) and install it via Blender Preferences (`Edit > Preferences > Add-ons > Install...`).

---

## 💡 Quick Start & Usage

1. **Select Mesh:** Select your target 3D model in the 3D Viewport.
2. **Add & Draw Virtual Curves:**
   * In **Object Mode**, choose a snap mode (**Center**, **Volume**, or **Surface**) and click **Add Curve**.
   * Right-click (`RMB`) to add points, or `Shift + RMB` to insert a point between existing nodes.
   * Left-click to select a point and press **`G`** (followed by **`X`, `Y`, or `Z`**, or hold `MMB`) to move it precisely. Press `Tab` or `ESC` to finish.
3. **Add Boundaries:**
   * Click **Add Boundary** (automatically switches to **Edit Mode**), select a closed edge loop, and click **Add Boundary** again.
   * *(Optional)* Click **Symmetrize** to automatically generate the paired boundary.
4. **Pick Segments:**
   * Click **Pick Segment** and left-click on mesh sections to assign segments. Click outside the mesh to exit.
5. **Configure & Calculate:**
   * Set custom material densities ($kg/m^3$) in the segments table and check/uncheck curves to include in the summary.
   * Click **Calculate** to compute volumes, masses, curve lengths, Center of Mass, inertia ellipsoid, and ground support loads.
   * Toggle global visibility of overlays anytime in **Viewport Overlays**.

---

## 👥 Authors & Credits

*   **Project Lead:** Quazzy ([@Quazzy23](https://github.com/Quazzy23))
*   **Development:** Created with the support of Google AI Gemini.
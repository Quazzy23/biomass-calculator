# 🧬 BioMass Calculator for Blender

**BioMass Calculator** is a lightweight, non-destructive topological volume, mass, and morphometric calculation addon designed for Blender 4.0–5.1. It allows paleontologists, 3D artists, and modelers to divide complex creatures into virtual segments, measure lengths, heights, calculate precise volumes ($m^3$) and masses ($kg$), and render real-time GPU overlays without altering base geometry.

---

## 🌟 Key Features

*   **Non-Destructive Segmentation:** Split models into virtual compartments using edge-loop partitions without altering underlying geometry.
*   **Virtual Curves & Measurements:** Measure spine length, wingspan, and other morphometric parameters using smart snap modes (Center, Volume, Surface).
*   **Precise Volume & Mass Engine:** Compute accurate volumes ($m^3$) and masses ($kg$) based on custom material densities ($kg/m^3$) for each segment.
*   **Adaptive Scientific Units:** Automatically formats values with 2 decimal places using appropriate SI prefixes (from milligrams and mm³ up to megatons and km³).
*   **External API Support:** Exposes all raw SI metrics and curve lengths directly via Blender Python API (`obj.biomass_settings`) for external scripts and databases.

---

## 🚀 Installation

Download the latest release `.zip` from [Releases](https://github.com/Quazzy23/biomass-calculator/releases) and install it via Blender Preferences (`Edit > Preferences > Add-ons > Install...`).

---

## 💡 Quick Start & Usage

1. **Select Mesh:** Select your target 3D model in the 3D Viewport.
2. **Add & Draw Virtual Curves:**
   * In **Object Mode**, choose a snap mode (**Center**, **Volume**, or **Surface**) and click **Add Curve**.
   * Right-click (`RMB`) to place points.
   * Select a point and press **`G`** (followed by **`X`, `Y`, or `Z`** if needed) to move it precisely. Press `Tab` or `ESC` to finish.
3. **Add Boundaries:**
   * Switch to **Edit Mode**, select a closed edge loop where you want to partition the model.
   * Click **Add Boundary** in the BioMass N-Panel.
   * *(Optional)* Click **Symmetrize** to automatically generate the paired boundary.
4. **Pick Segments:**
   * Click **Pick Segment** and left-click on mesh sections to assign segments.
5. **Configure & Calculate:**
   * Check/uncheck curves to include them in the final summary.
   * Set custom material densities ($kg/m^3$) in the segments table.
   * Click **Calculate** to get all volumes, masses, and curve lengths.

---

## 👥 Authors & Credits

*   **Project Lead:** Quazzy ([@Quazzy23](https://github.com/Quazzy23))
*   **Development:** Created with the support of Google AI Gemini.
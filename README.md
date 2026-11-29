# 🧬 BioMass Calculator for Blender

**BioMass Calculator** is a lightweight, non-destructive topological volume and mass calculation addon designed for Blender 4.0–5.1. It allows paleontologists, 3D artists, and modelers to divide complex creatures and 3D meshes into virtual segments using edge-loop partitions, calculate precise volumes ($m^3$) and masses ($kg$), and render real-time GPU overlays without altering base geometry.

---

## 🌟 Key Features

*   **Non-Destructive Segmentation:** Split models into virtual compartments using edge-loop partitions without altering underlying geometry.
*   **Real-Time GPU Overlays:** Instant semi-transparent yellow cutting membranes and clean normal-offset active segment highlighting in the viewport.
*   **Smart Interactive Picker:** Modal raycast & BFS island traversal tool to quickly select and assign mesh segments in Object Mode.
*   **Symmetry Auto-Detection:** Automatically mirror virtual boundaries to symmetric body parts (e.g., left/right limbs or horns) with a 1mm tolerance.
*   **Precise Volume & Mass Engine:** Automatic hole-filling (`bmesh.ops.holes_fill`) on open segment slices to compute accurate metrics based on custom material density ($kg/m^3$).
*   **Topology Safeguards:** Built-in manifold validation that automatically aborts calculations and flags errors on broken or non-watertight meshes.

---

## 🚀 Installation

Download the latest release `.zip` from [Releases](https://github.com/Quazzy23/biomass-calculator/releases) and install it via Blender Preferences (`Edit > Preferences > Add-ons > Install...`).

---

## 💡 Quick Start & Usage

1. **Select Mesh:** Select your target 3D model in the 3D Viewport.
2. **Add Boundaries:**
   * Switch to **Edit Mode**, select a closed edge loop where you want to partition the model.
   * Click **Add Boundary** in the BioMass N-Panel. A yellow cutting membrane will render instantly.
   * *(Optional)* Click **Symmetrize** to automatically generate the paired boundary on the opposite side.
3. **Pick Segments:**
   * Switch to **Object Mode**.
   * Click **Pick Segment** and left-click on mesh sections to create and assign segments.
4. **Configure & Calculate:**
   * Set custom material densities ($kg/m^3$) in the segments table (water default is `1000.0 kg/m³`).
   * Click **Calculate Mass** to get individual and total volumes and masses.

---

## 👥 Authors & Credits

*   **Project Lead:** Quazzy ([@Quazzy23](https://github.com/Quazzy23))
*   **Development:** Created with the support of Google AI Gemini.
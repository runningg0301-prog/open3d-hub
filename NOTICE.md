# Upstream Data Sources & Licensing Notice

**open3d-hub** is a metadata index and on-demand download tool. **No 3D model binaries are redistributed in this repository.** Every asset is downloaded directly from its official upstream source under that source's licence, and `fetch` automatically records attributions in `CREDITS.md`.

| Source | Licence | Notes |
|---|---|---|
| [Sozai Search MCP](https://github.com/kanaworksai-hue/sozai-search-mcp) | MIT (code & index metadata) | Published catalog covering Poly Haven, ambientCG, Mint, KayKit, Polygonal Mind, Open Source Avatars, NASA, Kenney, Quaternius, and Megascans listings. |
| [Poly Haven](https://polyhaven.com) | CC0 1.0 | **Powered by Poly Haven.** Assets downloaded directly from Poly Haven API. |
| [ambientCG](https://ambientcg.com) | CC0 1.0 | Materials, HDRIs, models, terrains. |
| [Mint Originals](https://github.com/mintdotgg/free-3d-models) | CC0 1.0 | AI-generated 3D models & dioramas. |
| [KayKit](https://kaylousberg.com) / [Polygonal Mind](https://github.com/ToxSam/cc0-models-Polygonal-Mind) / [Open Source Avatars](https://www.opensourceavatars.com) | CC0 1.0 | Downloaded directly from GitHub / Arweave. |
| [Kenney](https://kenney.nl) / [Quaternius](https://quaternius.com) | CC0 1.0 | Indexed metadata; extract from user-downloaded official kit zips via `--local-dir`. |
| [NASA 3D Resources](https://science.nasa.gov/3d-resources/) | NASA Media Guidelines | Credit NASA; do not imply NASA endorsement. |
| [Quixel Megascans](https://www.fab.com/sellers/Quixel) | Fab Standard License | Listing links only; claim & download via Fab. |
| [Amazon Berkeley Objects (ABO)](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) | CC-BY 4.0 | Direct `.glb` from AWS Open Data S3. |
| [Smithsonian 3D Digitization](https://3d.si.edu/) | CC0 1.0 | Bundled 2,407-entry CC0 index (`catalogs/smithsonian.jsonl.gz`) derived from `allenai/objaverse-xl` (`smithsonian/smithsonian.parquet`). |
| [Google Scanned Objects (GSO)](https://app.gazebosim.org/GoogleResearch/fuel/models) | CC-BY 4.0 | Downloaded directly from Gazebo Fuel API. |
| [Objaverse 1.0](https://objaverse.allenai.org/) / [Objaverse-XL](https://huggingface.co/datasets/allenai/objaverse-xl) | ODC-By 1.0 (dataset); individual models carry their original Sketchfab/GitHub licences | Verify the individual asset's upstream licence before commercial use. |
| [TRELLIS-500K](https://huggingface.co/datasets/JeffreyXiang/TRELLIS-500K) | MIT (metadata/captions) | Curated captions and aesthetic scores for ABO, HSSD, 3D-FUTURE, Toys4K, Objaverse-XL Sketchfab & GitHub. |
| [HSSD-200](https://huggingface.co/datasets/hssd/hssd-models) | HSSD Academic / Non-Commercial | Gated Hugging Face dataset; requires accepting terms and setting `HF_TOKEN`. |
| [3D-FUTURE / 3D-FRONT](https://tianchi.aliyun.com/specials/promotion/alibaba-3d-future) | Alibaba Academic License (Non-Commercial) | Indexed metadata; extract from user-downloaded academic archive via `--local-dir`. |
| [Toys4K](https://github.com/rehg-lab/lowshot-shapebias/tree/main/toys4k) | Academic / CC-BY (verify upstream) | Indexed metadata; extract via `--local-dir`. |
| [Khronos glTF Sample Assets](https://github.com/KhronosGroup/glTF-Sample-Assets) | CC0 / CC-BY 4.0 (per model README) | Official glTF 2.0 PBR showcase and test assets. |
| [ThreeDScans](https://threedscans.com/) | CC0 / Public Domain | High-resolution museum sculpture scans (`.stl.zip`). |
| [OpenGameArt](https://opengameart.org/) (`nyuuzyou/OpenGameArt-*`) | CC0 / CC-BY 3.0 / CC-BY 4.0 | Community 3D game asset packs indexed from public Hugging Face JSONL mirrors. |
| [PartNet-Mobility](https://huggingface.co/datasets/sapien-sim/PartNetMobility) | PartNet-Mobility Academic / Non-Commercial | Articulated URDF+OBJ interactive 3D objects; gated HF dataset (`HF_TOKEN`). |
| [BlenderKit Free](https://www.blenderkit.com/) | CC0 / BlenderKit Royalty-Free | Queried live via public API (`is_free:true`). |
| [Sketchfab Free](https://sketchfab.com/features/free-3d-models) | CC0 / CC-BY / CC-BY-NC (per model) | Queried live via Sketchfab Data API v3 (`downloadable=true`); historical ~798k models also available directly via Objaverse 1.0, newer models downloadable via personal `SKETCHFAB_API_TOKEN`. |
| [Poly Pizza](https://poly.pizza/) | CC0 / CC-BY 3.0 | Queried live via REST API with free `POLYPIZZA_API_KEY`. |

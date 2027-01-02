# Decalit 1.2.4 testing branch

[Decalit](decalit/) on this branch contains a test build. The approved release remains 1.2.0.

[Blender Extensions changelog since 1.2.0](decalit-1.2.4-changelog.md) · [Test checklist and results](decalit-1.2.4-testing.md)

## Published add-on source snapshots

On the main branch, these folders contain the files extracted from publicly approved Blender Extensions packages. They are release snapshots, not a reconstruction of the historical development repository.

| Package | Public release date | Source | Official ZIP SHA-256 |
| --- | --- | --- | --- |
| AutoMat 1.3.1 | 2026-07-16 | [Version history](https://extensions.blender.org/add-ons/bam/versions/) · [ZIP](https://extensions.blender.org/download/sha256:5dbbde5a9dbc0a72218affd6a3ef30d7e421adbc086d36f7149952a20969da9c/add-on-bam-v1.3.1.zip) | `5dbbde5a9dbc0a72218affd6a3ef30d7e421adbc086d36f7149952a20969da9c` |
| Decalit 1.2.0 | 2026-12-22 | [Version history](https://extensions.blender.org/add-ons/bam-decalit/versions/#v120) · [ZIP](https://extensions.blender.org/download/sha256:96280b10eec82c79e487cf576fa8606aa32442cdb7df464f7378d03a31767d2b/add-on-bam-decalit-v1.2.0.zip) | `96280b10eec82c79e487cf576fa8606aa32442cdb7df464f7378d03a31767d2b` |

## Layout and licensing

- [AutoMat](automat/BAM/) preserves the package's top-level `BAM/` directory.
- [Decalit](decalit/) preserves the package's root layout.
- The code licenses are declared in the original `blender_manifest.toml` files as [GPL-3.0-or-later](https://www.gnu.org/licenses/gpl-3.0.html). Asset-specific license notices and credits supplied in the original packages remain intact. See [Decalit visual assets](decalit/resources/LICENSE.txt) for its CC0 notice.
- The released files on main are unchanged. Install the approved ZIP through Blender Extensions or the official download links instead of installing this entire repository.

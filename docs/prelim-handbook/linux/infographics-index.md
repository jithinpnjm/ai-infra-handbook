---
title: "Linux Prelims — Infographic Index"
sidebar_label: "Infographic Index"
sidebar_position: 11
description: "Index of visual study assets mapped to the Linux prelim handbook chapters and website paths."
---

# Linux Prelims — Infographic Index

This page is the source-of-truth index for the rich raster infographics created for the Linux prelim syllabus. Keep each image mapped to its actual handbook chapter. Do not publish an image under a different chapter merely because the subject is related.

## Generated image assets

| ID | Image / topic | Prelim handbook source | Intended asset filename | Website URL after upload | Status |
|---|---|---|---|---|---|
| LNX-01 | The Big Picture — Seven Linux Boot Stages | [Chapter 01 — Boot and Processes](./01-boot-and-processes.md), boot section | `/img/linux-prelims/01-linux-boot-stages.jpg` | `/img/linux-prelims/01-linux-boot-stages.jpg` | Generated raster JPG; pending binary upload |
| LNX-02 | Linux Processes — Lifecycle, Internals and Troubleshooting | [Chapter 01 — Boot and Processes](./01-boot-and-processes.md), processes section | `/img/linux-prelims/02-linux-processes.jpg` | `/img/linux-prelims/02-linux-processes.jpg` | Generated raster JPG; pending binary upload and technical review |
| LNX-03 | systemd — The Control Plane of Linux User Space | [Chapter 05 — systemd, Logging and Time](./05-systemd-logging-and-time.md) | `/img/linux-prelims/05-systemd-control-plane.jpg` | `/img/linux-prelims/05-systemd-control-plane.jpg` | Generated raster JPG; pending binary upload and technical review |

## Website integration

The intended public paths above assume the images are committed under:

```text
static/img/linux-prelims/
├── 01-linux-boot-stages.jpg
├── 02-linux-processes.jpg
└── 05-systemd-control-plane.jpg
```

Once the raster files are uploaded, reference them from Docusaurus Markdown/MDX using:

```md
![The seven Linux boot stages](/img/linux-prelims/01-linux-boot-stages.jpg)
![Linux process lifecycle and troubleshooting](/img/linux-prelims/02-linux-processes.jpg)
![systemd control plane](/img/linux-prelims/05-systemd-control-plane.jpg)
```

## Chapter mapping rules

- **Chapter 01** contains both boot and process material. LNX-01 and LNX-02 belong here.
- **Chapter 05** is the dedicated systemd, logging and time chapter. LNX-03 belongs there, even though systemd also appears in the boot sequence.
- Future images must be added to this index with a stable ID, exact source chapter, filename, website URL and asset status.
- Only rich raster images (PNG/JPG/WebP) matching the agreed visual reference should be listed as publishable study assets. Mechanical SVG flowcharts and draft collages are not part of this index.

## Asset status convention

- **Generated** — raster image exists locally.
- **Technical review** — labels, commands and claims are being checked against the exact handbook chapter.
- **Uploaded** — binary image exists at the intended repository path.
- **Published** — website build renders the image at its public URL.

> Current state: the three raster JPGs have been generated locally. They have **not** been uploaded to the repository yet. The website URLs are planned paths and will work only after the binary files are committed.

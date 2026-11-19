"""Devices, kernels and distributions S7-buntu knows about (data/*.toml)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split(".") if p.isdigit())


@dataclass
class Device:
    id: str
    name: str
    models: list[str]
    codename: str
    soc: str
    screen: str
    partitions: dict[str, str]
    partition_sizes: dict[str, int]
    download_mode: dict

    def matches_model(self, model: str) -> bool:
        model = model.strip().upper()
        return any(model.startswith(m.upper()) for m in self.models)


@dataclass
class Kernel:
    id: str
    name: str
    version: str
    devices: list[str]
    status: str
    notes: str
    boot: dict
    release_tag: str = ""
    asset: str = ""


@dataclass
class Distro:
    id: str
    name: str
    desktop: str
    family: str
    summary: str
    support_until: str
    index_url: str
    image_regex: str
    root_fs: str
    root_label: str
    systemd: int
    min_kernel: str
    first_boot: str
    checksum_file: str = ""
    checksum_regex: str = ""

    def runs_on(self, kernel: Kernel) -> bool:
        return _version_tuple(kernel.version) >= _version_tuple(self.min_kernel)

    def incompatibility(self, kernel: Kernel) -> str | None:
        if self.runs_on(kernel):
            return None
        return (f"{self.name} ships systemd {self.systemd}, which needs Linux "
                f"{self.min_kernel} or newer; {kernel.name} is {kernel.version}.")


@dataclass
class Catalog:
    devices: dict[str, Device] = field(default_factory=dict)
    kernels: dict[str, Kernel] = field(default_factory=dict)
    distros: dict[str, Distro] = field(default_factory=dict)

    def kernels_for(self, device: Device) -> list[Kernel]:
        return [k for k in self.kernels.values() if device.id in k.devices]

    def device_for_model(self, model: str) -> Device | None:
        for d in self.devices.values():
            if d.matches_model(model):
                return d
        return None


def _load_dir(path: Path, cls):
    out = {}
    for f in sorted(path.glob("*.toml")):
        with open(f, "rb") as fh:
            data = tomllib.load(fh)
        known = set(cls.__dataclass_fields__)
        obj = cls(**{k: v for k, v in data.items() if k in known})
        out[obj.id] = obj
    return out


def load(data_dir: Path | None = None) -> Catalog:
    if data_dir is None:
        data_dir = Path(str(resources.files("s7buntu") / "data"))
    return Catalog(
        devices=_load_dir(data_dir / "devices", Device),
        kernels=_load_dir(data_dir / "kernels", Kernel),
        distros=_load_dir(data_dir / "distros", Distro),
    )

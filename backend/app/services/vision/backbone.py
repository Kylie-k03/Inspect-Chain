"""Feature backbones for PatchCore. Owner: P1.

Returns mid-level features (stride 8 and stride 16) for a batch of RGB images in [0, 1].

  resnet18          pretrained on ImageNet, light (CPU friendly)
  wide_resnet50_2   pretrained, the PatchCore paper's default, heavier
  tiny-random       a small fixed-seed network for tests: no download, deterministic

Pretrained weights are downloaded once by torchvision into the torch cache.
"""

from __future__ import annotations

from functools import lru_cache

import torch
from torch import nn

IMAGENET_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
IMAGENET_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)
BACKBONES = ("resnet18", "wide_resnet50_2", "tiny-random")


class _ResNetMid(nn.Module):
    def __init__(self, net: nn.Module) -> None:
        super().__init__()
        self.stem = nn.Sequential(net.conv1, net.bn1, net.relu, net.maxpool)
        self.layer1, self.layer2, self.layer3 = net.layer1, net.layer2, net.layer3

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        x = self.layer1(self.stem(x))
        f2 = self.layer2(x)
        return f2, self.layer3(f2)


class _TinyMid(nn.Module):
    """Stride-8 and stride-16 features from a fixed random network (tests only)."""

    def __init__(self) -> None:
        super().__init__()
        g = torch.Generator().manual_seed(1234)

        def conv(cin: int, cout: int, stride: int) -> nn.Conv2d:
            c = nn.Conv2d(cin, cout, 3, stride=stride, padding=1)
            with torch.no_grad():
                c.weight.copy_(torch.randn(c.weight.shape, generator=g) * (2.0 / (cin * 9)) ** 0.5)
                c.bias.zero_()
            return c

        self.a = nn.Sequential(conv(3, 16, 2), nn.ReLU(), conv(16, 32, 2), nn.ReLU(), conv(32, 48, 2), nn.ReLU())
        self.b = nn.Sequential(conv(48, 64, 2), nn.ReLU())

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        f2 = self.a(x)
        return f2, self.b(f2)


@lru_cache(maxsize=4)
def load_backbone(name: str) -> nn.Module:
    if name == "tiny-random":
        net: nn.Module = _TinyMid()
    elif name in ("resnet18", "wide_resnet50_2"):
        import torchvision.models as tvm

        weights = {"resnet18": tvm.ResNet18_Weights.IMAGENET1K_V1,
                   "wide_resnet50_2": tvm.Wide_ResNet50_2_Weights.IMAGENET1K_V1}[name]
        net = _ResNetMid(getattr(tvm, name)(weights=weights))
    else:
        raise ValueError(f"unknown backbone {name!r}; choose from {BACKBONES}")
    net.eval()
    for p in net.parameters():
        p.requires_grad_(False)
    return net


def to_tensor(images: list) -> torch.Tensor:
    """List of HxWx3 float32 RGB arrays in [0, 1] -> normalised NCHW tensor."""
    x = torch.from_numpy(__import__("numpy").stack(images)).permute(0, 3, 1, 2).contiguous()
    return (x - IMAGENET_MEAN) / IMAGENET_STD

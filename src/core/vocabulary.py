"""Shared peripheral vocabulary (schema/peripherals.yaml).

Records store a canonical peripheral name; queries may use the canonical name
or any synonym, so ``canonical_peripheral("twai") == "can"``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
from typing import Mapping

import yaml

from .schema import schema_dir

PERIPHERALS_FILE = "peripherals.yaml"
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class PeripheralVocabulary:
    """Canonical peripheral names and the synonyms that map to them."""

    synonyms: Mapping[str, tuple[str, ...]]  # canonical -> synonyms

    @property
    def canonical_names(self) -> tuple[str, ...]:
        return tuple(sorted(self.synonyms))

    def canonical(self, name: str) -> str | None:
        """Canonical name for ``name`` (canonical or synonym), or None if unknown."""
        n = name.strip().lower()
        if n in self.synonyms:
            return n
        for canon, syns in self.synonyms.items():
            if n in syns:
                return canon
        return None

    def is_canonical(self, name: str) -> bool:
        return name in self.synonyms


# Names that cover several canonical peripherals: TI's USCI and eUSCI modules
# are UART, SPI and I2C blocks in one, and MSP430 errata file them under those.
# A module of a known type ("UCA0", "eUSCI_B1") is read more narrowly below.
UMBRELLA_NAMES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "usci": ("usart", "spi", "i2c"),
        "eusci": ("usart", "spi", "i2c"),
    }
)

# A USCI or eUSCI module of one type, as MSP430 code names it: type A modules
# ("UCA0", "eUSCI_A1") are UART and SPI, type B ("UCB0", "USCI_B1") SPI and I2C.
_USCI_TYPE_RE = re.compile(r"^(?:e?usci_?|uc)([ab])(\d*)$")
_USCI_TYPES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"a": ("usart", "spi"), "b": ("spi", "i2c")}
)

# GPIO ports and pins: "gpioa", "gpio_b", "gpio36", "pa8", "pb12".
_GPIO_RE = re.compile(r"^(?:gpio_?(?:[a-z]|\d+)|p[a-z]\d{1,2})$")
# An instance number after a block name: "i2c1", "usart2", "eusci_a0", "tim_16".
_INSTANCE_RE = re.compile(r"^([a-z][a-z0-9]*?[a-z])(?:_?\d+)$")


@dataclass(frozen=True, slots=True)
class PeripheralName:
    """How a query's peripheral name was read.

    ``canonical``: the canonical peripheral names it stands for (more than one
    for an umbrella name such as "usci"). ``how``: "name" (a canonical name or
    synonym), "instance" (a numbered instance, port or pin of a block:
    "I2C1", "GPIOA", "PA8") or "umbrella". ``word``: the name as given, lower
    case, without separators ("i2c1"), so records tagged with that exact
    instance can be put first.
    """

    canonical: tuple[str, ...]
    how: str
    word: str


def instance_base(name: str) -> str | None:
    """The block name in a numbered instance name, or None.

    "i2c1" -> "i2c", "usart_2" -> "usart", "eusci_a0" -> "eusci",
    "timer_a3" -> "timer". "dma2d" and "i2c" themselves are not instances.
    """
    n = name.strip().lower()
    m = _INSTANCE_RE.match(n)
    if m:
        return m.group(1).rstrip("_")
    parts = [p for p in re.split(r"[^a-z0-9]+", n) if p]
    if len(parts) == 2 and re.fullmatch(r"[a-z]\d*", parts[1]):
        # "eusci_a0", "usci_b1", "timer_a": a letter (and number) after the block.
        return parts[0]
    return None


def is_gpio_name(name: str) -> bool:
    """True for a GPIO port or pin name: "GPIOA", "GPIO36", "PA8"."""
    return bool(_GPIO_RE.match(name.strip().lower()))


def read_peripheral_name(
    name: str, known: Mapping[str, tuple[str, ...]] | None = None
) -> PeripheralName | None:
    """Read a query's peripheral name, or None when it names no known block.

    ``known`` maps extra words to canonical names (the query layer's search
    words); the core vocabulary is always used.
    """
    vocab = peripheral_vocabulary()

    def lookup(word: str) -> tuple[str, ...] | None:
        c = vocab.canonical(word)
        if c is not None:
            return (c,)
        if word in UMBRELLA_NAMES:
            return UMBRELLA_NAMES[word]
        if known is not None and word in known:
            return known[word]
        return None

    n = name.strip().lower()
    word = re.sub(r"[^a-z0-9]", "", n)
    for form in dict.fromkeys((n, word, n.replace("-", "_").replace(" ", "_"))):
        found = lookup(form)
        if found:
            how = "umbrella" if form in UMBRELLA_NAMES else "name"
            return PeripheralName(found, how, word)
    usci = _USCI_TYPE_RE.match(word)
    if usci:
        how = "instance" if usci.group(2) else "umbrella"
        return PeripheralName(_USCI_TYPES[usci.group(1)], how, word)
    if is_gpio_name(n):
        return PeripheralName(("gpio",), "instance", word)
    base = instance_base(n)
    if base is not None:
        found = lookup(base)
        if found:
            return PeripheralName(found, "instance", word)
    return None


def check_vocabulary(raw: object) -> list[str]:
    """Problems in a parsed peripherals.yaml (empty list when it is valid)."""
    if not isinstance(raw, dict) or not raw:
        return ["must be a non-empty mapping of canonical name -> list of synonyms"]
    problems: list[str] = []
    owner: dict[str, str] = {}
    for canon, syns in raw.items():
        if not isinstance(canon, str) or not _NAME_RE.match(canon):
            problems.append(f"{canon!r}: invalid name (lower case, [a-z][a-z0-9_]*)")
            continue
        if syns is None:
            syns = []
        if not isinstance(syns, list):
            problems.append(f"{canon}: synonyms must be a list")
            continue
        for s in syns:
            if not isinstance(s, str) or not _NAME_RE.match(s):
                problems.append(f"{canon}: invalid synonym {s!r}")
            elif s in raw:
                problems.append(f"{canon}: synonym {s!r} is also a canonical name")
            elif s in owner:
                problems.append(f"{canon}: synonym {s!r} already belongs to {owner[s]!r}")
            else:
                owner[s] = canon
    return problems


@lru_cache(maxsize=1)
def peripheral_vocabulary() -> PeripheralVocabulary:
    """The bundled vocabulary. Raises ValueError if the file is malformed."""
    path = schema_dir() / PERIPHERALS_FILE
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    problems = check_vocabulary(raw)
    if problems:
        raise ValueError(f"{PERIPHERALS_FILE}: " + "; ".join(problems))
    return PeripheralVocabulary(
        MappingProxyType({k: tuple(v or ()) for k, v in raw.items()})
    )


def canonical_peripherals(name: str) -> tuple[str, ...] | None:
    """Canonical names for a query's peripheral name, instances and umbrella names
    included ("i2c1" -> ("i2c",), "usci" -> ("usart", "spi", "i2c")); None if unknown."""
    reading = read_peripheral_name(name)
    return reading.canonical if reading else None


def canonical_peripheral(name: str) -> str | None:
    """Canonical peripheral name for a name or synonym, or None if not in the vocabulary."""
    return peripheral_vocabulary().canonical(name)

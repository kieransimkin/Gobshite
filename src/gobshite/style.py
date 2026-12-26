from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

ERAS = {
    "old-english": (450, 1150), "middle-english": (1150, 1500),
    "tudor": (1485, 1603), "shakespearean": (1590, 1613),
    "restoration": (1660, 1714), "georgian": (1714, 1837),
    "victorian": (1837, 1901), "edwardian": (1901, 1910),
    "wartime": (1914, 1945), "post-war": (1945, 1960),
    **{f"{y}s": (y, y + 9) for y in range(1950, 2030, 10)},
    "contemporary": (2020, None),
}
DIALECTS = (
    'general-british', 'cockney', 'estuary', 'mle', 'sussex', 'brighton',
    'kentish', 'bristolian', 'cornish-english', 'devonian', 'somerset', 'dorset',
    'scouse', 'mancunian', 'lancashire', 'cumbrian', 'geordie', 'mackem',
    'teesside', 'yorkshire', 'north-yorkshire', 'south-yorkshire', 'west-yorkshire', 'east-yorkshire',
    'brummie', 'black-country', 'east-midlands', 'norfolk', 'suffolk', 'glaswegian',
    'doric', 'dundonian', 'edinburgh', 'borders-scots', 'south-wales-english', 'valleys-english',
    'north-wales-english', 'belfast', 'ulster-english', 'ulster-scots', 'rp', 'east-end-cockney',
    'south-london', 'north-london', 'brighton-town-boy', 'essex', 'portsmouth', 'southampton',
    'isle-of-wight', 'surrey', 'hampshire', 'gloucestershire', 'plymouth', 'bolton',
    'wigan', 'cheshire', 'northumberland', 'county-durham', 'sheffield', 'leeds',
    'hull', 'potteries', 'shropshire', 'herefordshire', 'nottingham', 'derbyshire',
    'leicester', 'lincolnshire', 'cambridgeshire', 'highland-english', 'orkney', 'shetland',
    'scottish-english', 'central-scots', 'cardiff', 'swansea', 'west-wales-english', 'derry',
    'mid-ulster',
)
REGISTERS = ("general", "street-pub", "aristocratic", "academic", "military", "cant",
             "playground", "workplace", "football", "theatrical", "youth", "deadpan", "internet")
AUTHENTICITY = ("strict", "period-inspired", "modernised", "fusion")
TECHNIQUES = ("stupidity", "vulgarity", "absurdity", "metaphor", "rhyme", "alliteration",
              "invented_words", "simplification", "dialect_strength", "phonetic_spelling")

@dataclass(frozen=True)
class Style:
    era: str = "contemporary"
    year: int | None = None
    dialect: str = "general-british"
    register: str = "street-pub"
    authenticity: str = "period-inspired"
    fusion_dialect: str | None = None
    fusion_era: str | None = None
    stupidity: int = 80
    vulgarity: int = 75
    absurdity: int = 75
    metaphor: int = 80
    rhyme: int = 35
    alliteration: int = 60
    invented_words: int = 65
    simplification: int = 70
    dialect_strength: int = 80
    phonetic_spelling: int = 10
    preserve_structure: bool = True
    preserve_lines: bool = True
    preserve_rhyme_scheme: bool = False
    preserve_syllables: bool = False
    protected_terms: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self):
        for value, choices, name in ((self.era, ERAS, "era"), (self.dialect, DIALECTS, "dialect"),
                                     (self.register, REGISTERS, "register"), (self.authenticity, AUTHENTICITY, "authenticity")):
            if value not in choices:
                raise ValueError(f"Unknown {name}: {value}")
        if self.year is not None:
            if type(self.year) is not int or not 450 <= self.year <= 2100:
                raise ValueError("year must be an integer between 450 and 2100")
            start, end = ERAS[self.era]
            if self.year < start or (end is not None and self.year > end):
                raise ValueError("year conflicts with era; select a compatible era")
        for name in TECHNIQUES:
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError(f"{name} must be an integer from 0 to 100")
        for name in ("preserve_structure", "preserve_lines", "preserve_rhyme_scheme", "preserve_syllables"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be boolean")
        if self.fusion_era is not None and self.fusion_era not in ERAS:
            raise ValueError("Unknown fusion era")
        if self.fusion_dialect is not None and self.fusion_dialect not in DIALECTS:
            raise ValueError("Unknown fusion dialect")
        if (self.fusion_dialect or self.fusion_era) and self.authenticity != "fusion":
            raise ValueError("Fusion targets require authenticity=fusion")
        if self.authenticity == "fusion" and not (self.fusion_dialect or self.fusion_era):
            raise ValueError("Fusion requires a secondary era or dialect")
        if not isinstance(self.protected_terms, (list, tuple)) or any(not isinstance(x, str) or not x.strip() for x in self.protected_terms):
            raise ValueError("protected_terms must contain non-empty strings")
        object.__setattr__(self, "protected_terms", tuple(self.protected_terms))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Style:
        if not isinstance(data, dict):
            raise ValueError("Style must be an object")
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"Unknown style fields: {sorted(unknown)}")
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

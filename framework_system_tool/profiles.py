"""Profiles: one click for a set of hardware settings.

A profile is a plain dictionary of optional settings. Anything left as None is
not touched, so a profile that only changes the charge limit will not quietly
reset the keyboard backlight as a side effect.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Profile:
    name: str
    charge_limit: int | None = None
    kblight: int | None = None
    fp_led_level: str | None = None
    # "auto" restores EC control; "duty" pins the fans; None leaves them alone.
    fan_mode: str | None = None
    fan_duty: int | None = None
    description: str = ""
    builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Profile:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def commands(self) -> list[tuple[list[str], str]]:
        """Ordered (arguments, description) pairs to apply this profile.

        Fans are set last: if an earlier command fails and the run is aborted,
        the machine is left on automatic fan control rather than pinned.
        """
        steps: list[tuple[list[str], str]] = []
        if self.charge_limit is not None:
            steps.append((["--charge-limit", str(self.charge_limit)], f"charge limit {self.charge_limit}%"))
        if self.kblight is not None:
            steps.append((["--kblight", str(self.kblight)], f"keyboard backlight {self.kblight}%"))
        if self.fp_led_level:
            steps.append((["--fp-led-level", self.fp_led_level], f"power button LED {self.fp_led_level}"))
        if self.fan_mode == "auto":
            steps.append((["--autofanctrl"], "automatic fan control"))
        elif self.fan_mode == "duty" and self.fan_duty is not None:
            steps.append((["--fansetduty", str(self.fan_duty)], f"fan duty {self.fan_duty}%"))
        return steps

    def summary(self) -> str:
        parts = []
        if self.charge_limit is not None:
            parts.append(f"charge {self.charge_limit}%")
        if self.kblight is not None:
            parts.append(f"backlight {self.kblight}%")
        if self.fp_led_level:
            parts.append(f"LED {self.fp_led_level}")
        if self.fan_mode == "auto":
            parts.append("fans automatic")
        elif self.fan_mode == "duty" and self.fan_duty is not None:
            parts.append(f"fans {self.fan_duty}%")
        return ", ".join(parts) or "No settings"


DEFAULTS: list[Profile] = [
    Profile(
        name="Travel",
        charge_limit=60,
        kblight=0,
        fp_led_level="low",
        fan_mode="auto",
        description="Long battery life, nothing drawing power it does not need to",
        builtin=True,
    ),
    Profile(
        name="Desk",
        charge_limit=80,
        kblight=20,
        fp_led_level="auto",
        fan_mode="auto",
        description="Plugged in most of the day, pack held below full to slow ageing",
        builtin=True,
    ),
    Profile(
        name="Bench",
        charge_limit=100,
        kblight=50,
        fp_led_level="high",
        fan_mode="auto",
        description="Full charge for a day away from power",
        builtin=True,
    ),
]


@dataclass
class ProfileStore:
    profiles: list[Profile] = field(default_factory=list)

    @classmethod
    def load(cls, raw: list[dict[str, Any]] | None) -> ProfileStore:
        if not raw:
            return cls(profiles=[Profile(**p.to_dict()) for p in DEFAULTS])
        loaded = []
        for entry in raw:
            try:
                loaded.append(Profile.from_dict(entry))
            except (TypeError, ValueError):
                continue
        return cls(profiles=loaded or [Profile(**p.to_dict()) for p in DEFAULTS])

    def dump(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in self.profiles]

    def get(self, name: str) -> Profile | None:
        return next((p for p in self.profiles if p.name == name), None)

    def upsert(self, profile: Profile) -> None:
        for index, existing in enumerate(self.profiles):
            if existing.name == profile.name:
                self.profiles[index] = profile
                return
        self.profiles.append(profile)

    def remove(self, name: str) -> bool:
        profile = self.get(name)
        if profile is None:
            return False
        self.profiles.remove(profile)
        return True

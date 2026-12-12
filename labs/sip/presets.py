# SPDX-License-Identifier: GPL-2.0-or-later
"""Pre-provisioned DMR private aliases. No phone numbers in RF or call events."""
from dataclasses import dataclass, field
import re
from types import MappingProxyType


def mobile(value):
    """Normalize Australian domestic and E.164 mobile forms, never dial strings."""
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|\+61)4[0-9]{8}",value):
        raise ValueError("Expected an Australian mobile number")
    return "0"+value[-9:]


@dataclass(frozen=True, init=False)
class Contacts:
    targets: tuple = field(repr=False)
    aliases: object

    def __init__(self, pairs, *, reserved):
        aliases,targets = {},[]
        for alias,phone in pairs:
            target = mobile(phone)
            if (type(alias) is not int or not 0<alias<2**24 or alias in reserved or
                    alias in aliases or target in targets or len(targets)>=16):
                raise ValueError("Invalid or duplicate preset")
            aliases[alias] = f"contact-{len(targets)}"
            targets.append(target)
        if not targets:
            raise ValueError("Missing presets")
        object.__setattr__(self,"targets",tuple(targets))
        object.__setattr__(self,"aliases",MappingProxyType(aliases))

    @classmethod
    def from_panel(cls, directory, *, reserved):
        """Load a fixed snapshot of the dashboard presets, never dial strings."""
        from dmr_dashboard.sip_panel import ALIASES, read_file
        from dmr_dashboard.sip_plan import PRESET_FILE
        import json

        def unique(items):
            if len(items) != len(dict(items)):
                raise ValueError("Duplicate preset")
            return dict(items)

        try:
            data = json.loads(read_file(directory/PRESET_FILE,512),object_pairs_hook=unique)
            if type(data) is not dict or set(data) - set(ALIASES):
                raise ValueError("Invalid preset file")
            return cls([(int(k),v) for k,v in data.items()],reserved=reserved)
        except (ValueError,OSError):
            raise ValueError("Missing or invalid panel presets") from None

    def selector(self, key):
        # No raw alias, phone string, URI or keypad input at the IPC boundary.
        for index,value in enumerate(self.aliases.values()):
            if value==key:
                return bytes((ord("P"),index))
        raise ValueError("Unknown preset")

    def provision(self):
        return ("\n".join(self.targets)+"\n").encode("ascii")
